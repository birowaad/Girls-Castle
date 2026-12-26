"""The record of finished tasks: one line for every task a member finished, with when, how it went and what she sent.

Used by the course's record in the admin area (app/admin/done_log.py: every student of one course) and by the member's
own dashboard and "What I have done" page (app/member/routes.py: one member, all her courses). Read only: a line is a
LessonProgress marked "completed" (video, reading, task, weekly-plan task) or a finished ChallengeEntry, so a task that
is reopened leaves the record by itself.
"""
from datetime import date, timedelta

from sqlalchemy.orm import joinedload

from .achievement import day_window
from .courses.tasks import local_day
from .models import Challenge, ChallengeEntry, CourseModule, Lesson, LessonProgress, PartnerPair
from .models.base import utcnow

WEEK_DAYS = 7


def since(days, now=None):
    """UTC start of a period of `days` platform days (Riyadh) that ends today."""
    return day_window(local_day(now or utcnow()) - timedelta(days=days - 1))[0]


def entries(user_ids, program=None):
    """Finished tasks of these members, newest first; program=None = in every course and free challenge.
    [{"user", "at", "kind", "item", "program", "week", "score", "teacher_score", "feedback", "awaiting", "late",
      "progress" (LessonProgress or None), "entry" (ChallengeEntry or None)}]
    kind is the name of its label: "slot.<slot>" for a weekly-plan task, otherwise "today.kind.<lesson|task|...>"."""
    user_ids = list(user_ids)
    if not user_ids:
        return []
    out = []
    q = (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
         .join(CourseModule, CourseModule.id == Lesson.module_id)
         .options(joinedload(LessonProgress.user),
                  joinedload(LessonProgress.lesson).joinedload(Lesson.module).joinedload(CourseModule.program))
         .filter(LessonProgress.user_id.in_(user_ids), LessonProgress.status == "completed"))
    if program is not None:
        q = q.filter(CourseModule.program_id == program.id)
    for r in q:
        ls = r.lesson
        kind = f"slot.{ls.slot}" if ls.slot else "today.kind." + ("task" if ls.kind == "task" else "lesson")
        out.append({"user": r.user, "at": r.completed_at or r.updated_at, "kind": kind, "item": ls,
                    "program": ls.module.program, "week": ls.week_no, "score": r.score,
                    "teacher_score": r.teacher_score, "feedback": r.teacher_feedback, "awaiting": r.awaiting_grade,
                    "late": bool(r.is_late), "progress": r, "entry": None})
    q = (ChallengeEntry.query.join(Challenge, Challenge.id == ChallengeEntry.challenge_id)
         .options(joinedload(ChallengeEntry.user), joinedload(ChallengeEntry.challenge).joinedload(Challenge.program))
         .filter(ChallengeEntry.user_id.in_(user_ids), ChallengeEntry.status.in_(("done", "reviewed"))))
    if program is not None:
        q = q.filter(Challenge.program_id == program.id)
    for e in q:
        c = e.challenge
        out.append({"user": e.user, "at": e.done_at or e.updated_at,
                    "kind": "today.kind." + ("coach" if e.coach_seconds else "challenge"), "item": c,
                    "program": c.program, "week": None, "score": None, "teacher_score": None, "feedback": e.feedback,
                    "awaiting": False, "late": False, "progress": None, "entry": e})
    out.sort(key=lambda x: x["at"], reverse=True)
    return out


def open_items(program, today=None):
    """The course's tasks that are open now, in course order: released lessons, then challenges that have started."""
    lessons = [ls for m in program.modules for ls in m.lessons if ls.is_released()]
    challenges = (Challenge.query.filter(Challenge.program_id == program.id, Challenge.is_published.is_(True),
                                         Challenge.starts_on <= (today or date.today()))
                  .order_by(Challenge.starts_on, Challenge.id).all())
    return lessons + challenges


def summary(students, rows, items, now=None):
    """One line per student: {"user", "done", "total", "pct", "week", "last", "avg", "awaiting", "late", "missing"}.
    rows: entries() of the course; items: open_items(). Those who finished least come first: they need follow-up."""
    week = since(WEEK_DAYS, now)
    mine = {u.id: [] for u in students}
    for r in rows:
        if r["user"].id in mine:
            mine[r["user"].id].append(r)
    out = []
    for u in students:
        done_items = {r["item"] for r in mine[u.id]}
        missing = [i for i in items if i not in done_items]
        done = len(items) - len(missing)
        marks = [m for r in mine[u.id] for m in (r["score"], r["teacher_score"]) if m is not None]
        out.append({"user": u, "done": done, "total": len(items),
                    "pct": round(done / len(items) * 100) if items else 0,
                    "week": sum(1 for r in mine[u.id] if r["at"] >= week),
                    "last": mine[u.id][0]["at"] if mine[u.id] else None,
                    "avg": round(sum(marks) / len(marks)) if marks else None,
                    "awaiting": sum(1 for r in mine[u.id] if r["awaiting"]),
                    "late": sum(1 for r in mine[u.id] if r["late"]), "missing": missing})
    out.sort(key=lambda r: (r["done"], (r["user"].full_name or "").lower()))
    return out


def states(user, items):
    """Why each of these unfinished tasks of hers is not counted yet: {item: (translation key, values)}. Items with
    nothing at all from her are "nothing arrived", so the team can tell "not sent" from "sent but not enough"."""
    from .courses import partners
    from .courses.recording import length
    from .courses.tasks import pass_mark
    from .courses.week_plan import load
    lessons = [i for i in items if isinstance(i, Lesson)]
    rows = {r.lesson_id: r for r in LessonProgress.query.filter(
        LessonProgress.user_id == user.id, LessonProgress.lesson_id.in_([ls.id for ls in lessons] or [0]))}
    joined = {e.challenge_id for e in ChallengeEntry.query.filter_by(user_id=user.id)}
    pairs = {}
    for p in PartnerPair.query.filter(PartnerPair.lesson_id.in_([ls.id for ls in lessons if ls.slot == "partner"] or [0])):
        if user.id in p.ids():
            pairs.setdefault(p.lesson_id, p)
    out = {}
    for i in items:
        if not isinstance(i, Lesson):
            out[i] = ("donelog.st_joined", {}) if i.id in joined else ("donelog.st_nothing", {})
            continue
        r, secs = rows.get(i.id), 0
        if i.id in pairs:
            secs = partners.day_seconds(user.id, i.id, pairs[i.id].batch_id)
        if secs:
            need = load(i.module.program).get("partner_minutes") or 10
            out[i] = ("donelog.st_talk", {"have": length(secs), "need": length(need * 60)})
        elif r is None:
            out[i] = ("donelog.st_nothing", {})
        elif r.audio_key:
            out[i] = ("donelog.st_short", {"have": length(r.audio_seconds), "need": length(i.record_seconds)})
        elif r.score is not None and i.quiz:
            out[i] = ("donelog.st_quiz", {"score": r.score, "need": pass_mark(i)})
        else:
            out[i] = ("donelog.st_started", {})
    return out


def member_card(user, limit=5):
    """The dashboard card: {"rows": latest ones, "total", "week", "today"}."""
    rows = entries([user.id])
    week, today = since(WEEK_DAYS), since(1)
    return {"rows": rows[:limit], "total": len(rows), "week": sum(1 for r in rows if r["at"] >= week),
            "today": sum(1 for r in rows if r["at"] >= today)}
