"""Her achievement in one course: how many of the course's tasks she has done, and, once she has done them all, her
personal achievement level.

This is the shared data source for every page that shows course achievement (the challenge page today; the course
page, the teacher's dashboard and the Tower 2 achievement profile can call the same functions):

    from app.achievement import course_progress, coach_practice
    p = course_progress(user, program_id)   # dict, see below
    c = coach_practice(user)                 # her coach time inside challenges

What counts as a course task: every released lesson of the course (video, reading or task) and every published
challenge of the course (Challenge.program_id) that has started. Nothing here writes to the database.

Levels (only once the course is finished: every task done and, in a paid course, her batch ended), from how many of the course's challenges she finished on time (by their
end date): gold >= 90 %, silver >= 60 %, otherwise bronze. A course with no challenges is gold when complete.
To rename a level, change "ach.level.<code>" in translations; to move the thresholds, edit LEVELS.
"""
from datetime import date

LEVELS = [("gold", 0.9), ("silver", 0.6), ("bronze", 0.0)]


def level_for(on_time_ratio):
    return next(code for code, need in LEVELS if on_time_ratio >= need)


def course_progress(user, program_id, today=None):
    """{
        "lessons": {"done": n, "total": n}, "tasks": {...}, "challenges": {...},   # lessons = video/reading, tasks = task lessons
        "done": n, "total": n, "percent": 0..100,
        "on_time": n,              # course challenges finished by their end date + dated lessons sent by their due date
        "coach_minutes": n,        # her real minutes with the coach inside this course's challenges
        "complete": bool,          # the course is finished (courses/completion.py) and its challenges are done
        "level": "gold" | "silver" | "bronze" | None,   # only when complete
        "finished_at": datetime | None,                 # when the last task was done (when complete)
    }"""
    from .models import Lesson, CourseModule, LessonProgress, Challenge, ChallengeEntry
    today = today or date.today()
    lessons = (Lesson.query.join(CourseModule, CourseModule.id == Lesson.module_id)
               .filter(CourseModule.program_id == program_id).all())
    lessons = [x for x in lessons if x.is_released()]
    done_rows = LessonProgress.query.filter(
        LessonProgress.user_id == user.id, LessonProgress.status == "completed",
        LessonProgress.lesson_id.in_([x.id for x in lessons] or [0])).all()
    done_lessons = {lp.lesson_id: lp.completed_at for lp in done_rows}
    # lessons with a due date (weekly plan) count like challenges: sent by the due date = on time
    dated = [x for x in lessons if x.due_at]
    on_time_lessons = sum(1 for lp in done_rows if not lp.is_late and lp.lesson_id in {x.id for x in dated})
    challenges = Challenge.query.filter(Challenge.program_id == program_id, Challenge.is_published.is_(True),
                                        Challenge.starts_on <= today).all()
    entries = {e.challenge_id: e for e in ChallengeEntry.query.filter(
        ChallengeEntry.user_id == user.id, ChallengeEntry.challenge_id.in_([c.id for c in challenges] or [0]))}
    finished = {cid: e for cid, e in entries.items() if e.finished}
    by_id = {c.id: c for c in challenges}
    on_time = sum(1 for cid, e in finished.items() if e.done_at and e.done_at.date() <= by_id[cid].ends_on)

    tasks = [x for x in lessons if x.kind == "task"]
    reading = [x for x in lessons if x.kind != "task"]
    out = {
        "lessons": {"done": sum(1 for x in reading if x.id in done_lessons), "total": len(reading)},
        "tasks": {"done": sum(1 for x in tasks if x.id in done_lessons), "total": len(tasks)},
        "challenges": {"done": len(finished), "total": len(challenges)},
        "on_time": on_time + on_time_lessons,
        "coach_minutes": sum(int(round((e.coach_seconds or 0) / 60)) for e in finished.values()),
    }
    out["done"] = out["lessons"]["done"] + out["tasks"]["done"] + out["challenges"]["done"]
    out["total"] = out["lessons"]["total"] + out["tasks"]["total"] + out["challenges"]["total"]
    out["percent"] = int(round(100 * out["done"] / out["total"])) if out["total"] else 0
    from .courses.completion import state
    from .extensions import db
    from .models import Program
    out["complete"] = (bool(out["total"]) and out["done"] >= out["total"]
                       and (not lessons or state(user.id, db.session.get(Program, program_id))["finished"]))
    timed = len(challenges) + len(dated)
    out["level"] = level_for(out["on_time"] / timed if timed else 1.0) if out["complete"] else None
    stamps = [t for t in done_lessons.values() if t] + [e.done_at for e in finished.values() if e.done_at]
    out["finished_at"] = max(stamps) if out["complete"] and stamps else None
    return out


def coach_practice(user, program_id=None):
    """Her practice with the coach inside challenges: {"sessions": n, "minutes": n}. program_id=None = every challenge
    (Tower 2 free ones and course ones); a programme id = only that course's challenges."""
    from .models import Challenge, ChallengeEntry
    q = ChallengeEntry.query.join(Challenge, Challenge.id == ChallengeEntry.challenge_id).filter(
        ChallengeEntry.user_id == user.id, ChallengeEntry.coach_seconds.isnot(None))
    if program_id is not None:
        q = q.filter(Challenge.program_id == program_id)
    rows = q.all()
    return {"sessions": len(rows), "minutes": sum(int(round(e.coach_seconds / 60)) for e in rows)}


# ---------------------------------------------------------------- today's achievements
def day_window(day=None):
    """(start, end) in UTC of a platform day (Riyadh, like the course's "today's tasks")."""
    from datetime import datetime, timedelta
    from .courses.tasks import LOCAL_OFFSET, local_day
    from .models.base import utcnow
    day = day or local_day(utcnow())
    start = datetime.combine(day, datetime.min.time()) - LOCAL_OFFSET
    return start, start + timedelta(days=1)


def today_done(user, day=None):
    """Everything she finished on one platform day, newest first, each marked with the tower it belongs to:
    [{"kind", "title", "tower": 1|2|None, "program", "at", "minutes", "score", "teacher_score", "awaiting",
      "url"}]
    kind: lesson | task (course, Tower 1) · challenge | coach (a challenge, Tower 1 when it belongs to a paid course,
    otherwise Tower 2) · daily_coach (the coach's daily challenge) · room (practice with other members, e.g. the
    companion call). Shown on her profile, on the course page, to the admin and on the congratulation screens."""
    from flask import url_for as _url_for
    from sqlalchemy import func

    def url_for(endpoint, **kw):
        try:
            return _url_for(endpoint, **kw)
        except RuntimeError:     # outside a request (scripts, tests)
            return None
    from .extensions import db
    from .models import (Lesson, LessonProgress, ChallengeEntry, ProgressRecord, VoiceSession, PracticeRoom)
    start, end = day_window(day)
    out = []
    rows = (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
            .filter(LessonProgress.user_id == user.id, LessonProgress.status == "completed",
                    LessonProgress.completed_at >= start, LessonProgress.completed_at < end).all())
    for r in rows:
        ls = r.lesson
        out.append({"kind": "task" if ls.kind == "task" else "lesson", "title": ls, "tower": ls.module.program.tower or 1,
                    "program": ls.module.program, "at": r.completed_at, "minutes": None, "score": r.score,
                    "teacher_score": r.teacher_score, "awaiting": r.awaiting_grade,
                    "url": url_for("courses.lesson", lesson_id=ls.id)})
    for e in ChallengeEntry.query.filter(ChallengeEntry.user_id == user.id, ChallengeEntry.status.in_(("done", "reviewed")),
                                         ChallengeEntry.done_at >= start, ChallengeEntry.done_at < end):
        c = e.challenge
        out.append({"kind": "coach" if e.coach_seconds else "challenge", "title": c, "tower": 1 if c.program_id else 2,
                    "program": c.program, "at": e.done_at, "minutes": e.practice_minutes(), "score": None,
                    "teacher_score": None, "awaiting": False, "url": url_for("learning.challenge", challenge_id=c.id)})
    for p in ProgressRecord.query.filter(ProgressRecord.user_id == user.id, ProgressRecord.note.like("Daily challenge %"),
                                         ProgressRecord.created_at >= start, ProgressRecord.created_at < end):
        out.append({"kind": "daily_coach", "title": None, "tower": None, "program": None, "at": p.created_at,
                    "minutes": None, "score": None, "teacher_score": None, "awaiting": False,
                    "url": url_for("coach.page")})
    voice = (db.session.query(VoiceSession.room_id, func.sum(VoiceSession.seconds), func.min(VoiceSession.started_at))
             .filter(VoiceSession.user_id == user.id, VoiceSession.started_at >= start, VoiceSession.started_at < end,
                     VoiceSession.seconds > 0).group_by(VoiceSession.room_id).all())
    rooms = {r.id: r for r in PracticeRoom.query.filter(PracticeRoom.id.in_([v[0] for v in voice] or [0]))}
    for room_id, seconds, at in voice:
        if (seconds or 0) >= 60:
            room = rooms.get(room_id)
            out.append({"kind": "room", "title": room.title if room else "", "tower": None, "program": None, "at": at,
                        "minutes": int(seconds // 60), "score": None, "teacher_score": None, "awaiting": False,
                        "url": url_for("practice.index")})
    out.sort(key=lambda x: x["at"], reverse=True)
    return out
