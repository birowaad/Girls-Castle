"""How the paid (Tower 1) courses are going, shown to every member and visitor so she feels what she is missing and joins.

Abeer 2026-12-27: the paid students' progress in general, without names or task details. 2026-12-28: not the number of
students either, only percentages for all the students together, to show that there is movement and progress.

Privacy rules
- never a name, picture, mark, recording or task title, nor a line for one student;
- never how many students there are, nor a count that lets anyone work it out (tasks, minutes): percentages only,
  rounded to 5%;
- a batch shows only when SHOW_MIN of its students have finished something.
This is separate from the show / hide choice in classmates.py, which is about her first name and picture.
"""
import time
from datetime import timedelta

from flask import current_app

from ..extensions import db
from ..models.base import utcnow

SHOW_MIN = 3
DAYS = 7
CACHE_SECONDS = 300     # the same for everyone, so the busy pages do not count it again each time


def _rounded(pct):
    """To the nearest 5%; 100 only for a finished course, and never 0 when something is done."""
    if not pct:
        return 0
    return 100 if pct >= 100 else min(95, max(5, 5 * round(pct / 5)))


def _students(batch):
    """Confirmed students: not the team, nor teachers the trainer left out of the partner calls (partners.seats)."""
    from .partners import seats
    return [e.user_id for e, out, auto in seats(batch) if not (out or auto) and e.user.is_active]


def _batch_pulse(batch, now):
    """One running batch as plain data, or None when too few students have started."""
    from ..models import LessonProgress
    from .progress import overall
    program = batch.program
    ids = _students(batch)
    lessons = [ls for m in program.modules for ls in m.lessons]
    if len(ids) < SHOW_MIN or not lessons:
        return None
    since = now - timedelta(days=DAYS)
    recent = {ls.id for ls in lessons if ls.publish_at and since <= ls.publish_at <= now}   # opened in these days
    status, active, recent_done = {uid: {} for uid in ids}, set(), 0
    for uid, lid, st, at in db.session.query(
            LessonProgress.user_id, LessonProgress.lesson_id, LessonProgress.status, LessonProgress.completed_at).filter(
            LessonProgress.user_id.in_(ids), LessonProgress.lesson_id.in_([ls.id for ls in lessons])):
        status[uid][lid] = st
        if st == "completed":
            recent_done += lid in recent
            if at and at >= since:
                active.add(uid)
    whole = [overall(uid, program, status[uid], now, batch=batch) for uid in ids]
    if sum(1 for w in whole if w["done"]) < SHOW_MIN:
        return None
    return {"id": batch.id, "name_ar": program.name_ar, "name_en": program.name_en, "batch": batch.name, "week": whole[0]["current"],
            "course": _rounded(sum(w["pct"] for w in whole) / len(ids)),
            "tasks": _rounded(100 * recent_done / (len(recent) * len(ids))) if recent else 0,
            "active": _rounded(100 * len(active) / len(ids))}


def _collect(now):
    from ..models import Batch, Program
    from ..my_courses import LIVE_BATCH
    from .tasks import local_day
    today = local_day(now)
    batches = (Batch.query.join(Program).filter(
        Program.is_published.is_(True), Program.tower != 2, Batch.status.in_(LIVE_BATCH),
        Batch.start_date <= today, Batch.end_date >= today).order_by(Batch.start_date, Batch.id))
    return [p for p in (_batch_pulse(b, now) for b in batches) if p]


def _cached(now):
    if current_app.testing:
        return _collect(now)
    box = current_app.extensions.setdefault("course_pulse", {})
    if not box or time.monotonic() - box["at"] > CACHE_SECONDS:
        box.update(data=_collect(now), at=time.monotonic())
    return box["data"]


def _next_batch():
    """The first batch she can ask a seat in now."""
    from ..models import Batch, Program
    q = Batch.query.join(Program).filter(Program.is_published.is_(True), Program.tower != 2,
                                         Batch.status.in_(("open", "upcoming"))).order_by(Batch.start_date, Batch.id)
    return next((b for b in q if not b.is_full()), None)


def course_pulse(user, now=None):
    """None when there is nothing to show, otherwise {"courses": [{"name_ar", "name_en", "batch", "week", and the
    percentages "course", "tasks", "active" (0 = not shown)}], "state": "in" | "waiting" | "out", "next": Batch}."""
    from ..my_courses import tower1
    from ..towers import tower_open
    if not tower_open(1):
        return None
    data = _cached(now or utcnow())
    if not data:
        return None
    member = bool(user is not None and user.is_authenticated)
    out = {"courses": data}
    mine = tower1(user) if member else {"current": [], "waiting": []}
    out["state"] = "in" if mine["current"] else "waiting" if mine["waiting"] else "out"
    out["next"] = _next_batch() if out["state"] == "out" else None
    return out
