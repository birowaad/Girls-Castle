"""Her achievement in one course: how many of the course's tasks she has done, and, once she has done them all, her
personal achievement level.

This is the shared data source for every page that shows course achievement (the challenge page today; the course
page, the teacher's dashboard and the Tower 2 achievement profile can call the same functions):

    from app.achievement import course_progress, coach_practice
    p = course_progress(user, program_id)   # dict, see below
    c = coach_practice(user)                 # her coach time inside challenges

What counts as a course task: every released lesson of the course (video, reading or task) and every published
challenge of the course (Challenge.program_id) that has started. Nothing here writes to the database.

Levels (only once every task is done), from how many of the course's challenges she finished on time (by their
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
        "on_time": n,              # course challenges finished by their end date
        "coach_minutes": n,        # her real minutes with the coach inside this course's challenges
        "complete": bool,          # every task of the course is done (and there is at least one)
        "level": "gold" | "silver" | "bronze" | None,   # only when complete
        "finished_at": datetime | None,                 # when the last task was done (when complete)
    }"""
    from .models import Lesson, CourseModule, LessonProgress, Challenge, ChallengeEntry
    today = today or date.today()
    lessons = (Lesson.query.join(CourseModule, CourseModule.id == Lesson.module_id)
               .filter(CourseModule.program_id == program_id).all())
    lessons = [x for x in lessons if x.is_released()]
    done_lessons = {lp.lesson_id: lp.completed_at for lp in LessonProgress.query.filter(
        LessonProgress.user_id == user.id, LessonProgress.status == "completed",
        LessonProgress.lesson_id.in_([x.id for x in lessons] or [0]))}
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
        "on_time": on_time,
        "coach_minutes": sum(int(round((e.coach_seconds or 0) / 60)) for e in finished.values()),
    }
    out["done"] = out["lessons"]["done"] + out["tasks"]["done"] + out["challenges"]["done"]
    out["total"] = out["lessons"]["total"] + out["tasks"]["total"] + out["challenges"]["total"]
    out["percent"] = int(round(100 * out["done"] / out["total"])) if out["total"] else 0
    out["complete"] = bool(out["total"]) and out["done"] >= out["total"]
    out["level"] = level_for(on_time / len(challenges) if challenges else 1.0) if out["complete"] else None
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
