"""How the paid (Tower 1) courses are going, shown to every member so she feels what she is missing and joins.

Abeer 2026-12-27: all members see the paid students' progress in general, without task details and without names:
just "Student 1", "Student 2"...

Privacy rules
- never a name, picture, mark, recording or task title: a number and a rounded share of the course;
- the numbers follow a secret shuffle that is fixed for the batch, not the sign-up order and not the progress, so
  nobody can work out who is who from a list she knows; shares are rounded to 5% for the same reason;
- a batch shows only when SHOW_MIN of its students have finished something. A smaller batch is left out of the
  totals too;
- signed-out visitors get the totals only (rows=[]).
This is separate from the show / hide choice in classmates.py, which is about her first name and picture.
"""
import hashlib
import hmac
import time
from datetime import timedelta

from flask import current_app

from ..extensions import db
from ..models.base import utcnow

SHOW_MIN = 3
DAYS = 7
CACHE_SECONDS = 300     # the same for everyone, so the busy pages do not count it again each time


def _shuffle_key(batch_id, user_id):
    key = str(current_app.config["SECRET_KEY"]).encode()
    return hmac.new(key, f"pulse:{batch_id}:{user_id}".encode(), hashlib.sha256).digest()


def _rounded(pct):
    """To the nearest 5%; 100 only for a finished course, and never 0 for someone who has started."""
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
    lesson_ids = [ls.id for m in program.modules for ls in m.lessons]
    if len(ids) < SHOW_MIN or not lesson_ids:
        return None
    status, tasks, seconds, since = {uid: {} for uid in ids}, 0, 0, now - timedelta(days=DAYS)
    for uid, lid, st, at, secs in db.session.query(
            LessonProgress.user_id, LessonProgress.lesson_id, LessonProgress.status, LessonProgress.completed_at,
            LessonProgress.audio_seconds).filter(LessonProgress.user_id.in_(ids), LessonProgress.lesson_id.in_(lesson_ids)):
        status[uid][lid] = st
        if st == "completed" and at and at >= since:
            tasks += 1
            seconds += secs or 0
    rows, week = [], None
    for uid in sorted(ids, key=lambda i: _shuffle_key(batch.id, i)):
        whole = overall(uid, program, status[uid], now, batch=batch)
        week = whole["current"]
        if whole["done"]:
            rows.append({"n": len(rows) + 1, "user_id": uid, "pct": _rounded(whole["pct"])})
    if len(rows) < SHOW_MIN:
        return None
    return {"name_ar": program.name_ar, "name_en": program.name_en, "batch": batch.name, "week": week,
            "students": len(ids), "tasks": tasks, "minutes": seconds // 60, "rows": rows,
            "live": sum(1 for s in batch.sessions if since <= s.starts_at <= now)}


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
    """None when there is nothing to show, otherwise {"students", "tasks", "minutes", "live", "courses": [{"name_ar",
    "name_en", "batch", "week", "rows": [{"n", "pct", "me"}]}], "state": "in" | "waiting" | "out", "next": Batch}."""
    from ..my_courses import tower1
    from ..towers import tower_open
    if not tower_open(1):
        return None
    data = _cached(now or utcnow())
    if not data:
        return None
    member = bool(user is not None and user.is_authenticated)
    out = {k: sum(p[k] for p in data) for k in ("students", "tasks", "minutes", "live")}
    out["courses"] = [{**{k: p[k] for k in ("name_ar", "name_en", "batch", "week")},
                       "rows": [{"n": r["n"], "pct": r["pct"], "me": r["user_id"] == user.id} for r in p["rows"]]
                       if member else []} for p in data]
    mine = tower1(user) if member else {"current": [], "waiting": []}
    out["state"] = "in" if mine["current"] else "waiting" if mine["waiting"] else "out"
    out["next"] = _next_batch() if out["state"] == "out" else None
    return out
