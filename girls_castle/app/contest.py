"""The weekly contest (مسابقة الأسبوع): 20% off a course for the fastest, most committed and careful members.

Abeer's conditions (her A2 course's Telegram post), the same in both English towers:
  1. finish ALL the week's recorded exercises and be the first to send them complete,
  2. send them carefully (quality), without rushing or cutting corners,
  3. attend ALL the week's live sessions on time,
  4. take part and interact during the sessions.
The contest is about one week only (Sunday to Saturday, like the weekly challenge plan), so a member who joined
late can still win. The admin picks up to 3 winners a week.

What the platform checks by itself, per tower:
- Tower 1 (a paid course batch): (1) every course lesson released that week (or, if none is dated that week, every
  lesson released so far) is completed, and when the last one was done; (3) every live session of the batch that
  week is marked "present" by the trainer ("late" does not count as on time).
- Tower 2 (Way to Speak): (1) every published weekly challenge of that week is finished, and when; (3) she joined
  every live room of those challenges (and the grammar trainer's live lesson) within ON_TIME_MINUTES of its start.
(2) and (4) are the trainer's judgement: the admin confirms them when she picks the winners.

The prize: Tower 1 = 20% off her next course; Tower 2 = 20% off joining a Tower 1 course (models/contest.py).
"""
import secrets
from datetime import date, datetime, timedelta

from .extensions import db
from .models.base import utcnow

DISCOUNT_PERCENT = 20
MAX_WINNERS = 3
ON_TIME_MINUTES = 10      # Tower 2 live rooms: joining within this many minutes of the start counts as on time


def week_start(d=None):
    """The Sunday that starts d's week (the Castle's week runs Sunday to Saturday)."""
    d = d or date.today()
    return d - timedelta(days=(d.weekday() + 1) % 7)


def _range(sunday):
    start = datetime(sunday.year, sunday.month, sunday.day)
    return start, start + timedelta(days=7)


def _row(user, done, total, finished_at, live_ok, live_total, extra=None):
    exercises_ok = done >= total
    return dict(user=user, done=done, total=total, finished_at=finished_at if exercises_ok else None,
                exercises_ok=exercises_ok, live_ok=live_ok, live_total=live_total,
                eligible=exercises_ok and live_ok == live_total, **(extra or {}))


def _sort(rows):
    """Eligible first, fastest first; then the closest ones (most done)."""
    far = datetime.max
    rows.sort(key=lambda r: (not r["eligible"], r["finished_at"] or far, -(r["done"] + r["live_ok"]),
                             r["user"].full_name.lower()))
    for i, r in enumerate(r for r in rows if r["eligible"]):
        r["place"] = i + 1
    return rows


# ---------------------------------------------------------------- Tower 1: a course batch
def course_week(batch, sunday, user_ids=None):
    """Every paid student of the batch with her progress on the week's conditions, best first."""
    from .models import Enrollment, LessonProgress, Session, Attendance, PAID_ENROLLMENT
    start, end = _range(sunday)
    now = utcnow()
    lessons = [ls for m in batch.program.modules for ls in m.lessons]
    week = [ls for ls in lessons if ls.publish_at is not None and start <= ls.publish_at < end]
    dated = bool(week)
    if not dated:      # nothing dated this week: every lesson released by the end of the week
        week = [ls for ls in lessons if ls.publish_at is None or ls.publish_at < min(end, now)]
    ids = [ls.id for ls in week]
    sessions = [s for s in Session.query.filter(Session.batch_id == batch.id, Session.starts_at >= start,
                                                Session.starts_at < end, Session.starts_at <= now)]
    q = Enrollment.query.filter(Enrollment.batch_id == batch.id, Enrollment.status.in_(PAID_ENROLLMENT))
    if user_ids is not None:
        q = q.filter(Enrollment.user_id.in_(list(user_ids) or [0]))
    rows = []
    for e in q:
        prog = (LessonProgress.query.filter(LessonProgress.user_id == e.user_id, LessonProgress.lesson_id.in_(ids or [0]),
                                            LessonProgress.status == "completed", LessonProgress.completed_at < end)
                .all())
        present = {a.session_id: a.status for a in Attendance.query.filter(
            Attendance.user_id == e.user_id, Attendance.session_id.in_([s.id for s in sessions] or [0]))}
        on_time = sum(1 for s in sessions if present.get(s.id) == "present")
        late = sum(1 for s in sessions if present.get(s.id) == "late")
        tasks = [p for p in prog if p.lesson.kind == "task" and p.submission]
        rows.append(_row(e.user, len(prog), len(ids), max((p.completed_at for p in prog), default=None),
                         on_time, len(sessions), {"late": late, "tasks": tasks}))
    return {"tower": 1, "batch": batch, "sunday": sunday, "end": sunday + timedelta(days=6), "lessons": week,
            "dated": dated, "sessions": sessions, "rows": _sort(rows)}


# ---------------------------------------------------------------- Tower 2: the free weekly challenges
def _challenge_lives(challenges, now):
    """(room_id, start) for every live room of the week's challenges that has started: the challenge's own room,
    and the grammar trainer's live lesson added to the events calendar by the weekly plan."""
    from .models import Event
    out = {}
    for c in challenges:
        if c.room_id and c.room and c.room.created_at <= now:
            out[c.room_id] = c.room.created_at
        ev = Event.query.filter_by(title=f"Grammar live lesson: {c.title_en}"[:160]).first()
        if ev and ev.room_id and ev.starts_at <= now:
            out[ev.room_id] = ev.starts_at
    return sorted(out.items())


def challenges_week(sunday, user_ids=None):
    """Members who took part in the week's free challenges, with their progress on the conditions, best first."""
    from .models import Challenge, ChallengeEntry, User, VoiceSession
    start, end = _range(sunday)
    now = utcnow()
    challenges = (Challenge.query.filter(Challenge.period == "weekly", Challenge.is_published.is_(True),
                                         Challenge.starts_on >= sunday, Challenge.starts_on <= sunday + timedelta(days=6))
                  .order_by(Challenge.starts_on, Challenge.id).all())
    lives = _challenge_lives(challenges, now)
    ids = [c.id for c in challenges]
    entries = ChallengeEntry.query.filter(ChallengeEntry.challenge_id.in_(ids or [0])).all()
    by_user = {}
    for e in entries:
        by_user.setdefault(e.user_id, []).append(e)
    if user_ids is not None:
        by_user = {u: v for u, v in by_user.items() if u in set(user_ids)}
    rows = []
    for uid, es in by_user.items():
        user = db.session.get(User, uid)
        if user is None:
            continue
        done = [e for e in es if e.finished and e.done_at and e.done_at < end]
        on_time = 0
        for room_id, at in lives:
            first = (db.session.query(db.func.min(VoiceSession.started_at))
                     .filter(VoiceSession.user_id == uid, VoiceSession.room_id == room_id).scalar())
            if first is not None and first <= at + timedelta(minutes=ON_TIME_MINUTES):
                on_time += 1
        rows.append(_row(user, len(done), len(ids), max((e.done_at for e in done), default=None), on_time, len(lives),
                         {"reviewed": sum(1 for e in done if e.status == "reviewed"), "entries": done}))
    return {"tower": 2, "batch": None, "sunday": sunday, "end": sunday + timedelta(days=6), "challenges": challenges,
            "lives": lives, "rows": _sort(rows)}


# ---------------------------------------------------------------- discounts
def new_code():
    from .models import ContestAward
    while True:
        code = "GC20-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(5))
        if not ContestAward.query.filter_by(code=code).first():
            return code


def award(tower, sunday, user_ids, by, batch=None):
    """Give the week's winners their discount. Returns the new awards (winners already awarded are skipped).
    The caller commits."""
    from flask import url_for
    from .models import ContestAward
    from .services import notify
    out = []
    for uid in list(dict.fromkeys(user_ids))[:MAX_WINNERS]:
        exists = ContestAward.query.filter_by(user_id=uid, tower=tower, week_start=sunday,
                                              batch_id=batch.id if batch else None).first()
        if exists and exists.status != "cancelled":
            continue
        a = ContestAward(user_id=uid, tower=tower, week_start=sunday, batch_id=batch.id if batch else None,
                         percent=DISCOUNT_PERCENT, code=new_code(), status="issued", awarded_by_id=by.id)
        db.session.add(a)
        db.session.flush()
        notify(uid, "notif.contest_won_%d" % tower, url_for("programs.index"), pct=a.percent, code=a.code)
        apply_to_pending(a)
        out.append(a)
    return out


def apply_to_pending(a):
    """If she already asked for a seat in another course and has not paid yet, the discount goes on that seat."""
    from .models import Enrollment
    for e in Enrollment.query.filter_by(user_id=a.user_id, status="pending").order_by(Enrollment.created_at):
        if a.usable_for(e.batch) and not on_enrollment(e):
            a.status, a.enrollment_id = "reserved", e.id
            return e
    return None


def my_discounts(user):
    """Her discounts that are still to be used (issued, or reserved on a seat waiting for payment)."""
    from .models import ContestAward
    if user is None or not getattr(user, "is_authenticated", False):
        return []
    return (ContestAward.query.filter(ContestAward.user_id == user.id, ContestAward.status.in_(("issued", "reserved")))
            .order_by(ContestAward.created_at).all())


def on_enrollment(e):
    from .models import ContestAward
    return ContestAward.query.filter_by(enrollment_id=e.id, status="reserved").first() if e and e.id else None


def reserve_for(e):
    """She asked for a seat: put her oldest usable discount on it. Returns the award or None. Caller commits."""
    if on_enrollment(e):
        return on_enrollment(e)
    for a in my_discounts(e.user):
        if a.usable_for(e.batch):
            a.status, a.enrollment_id = "reserved", e.id
            return a
    return None


def enrollment_changed(e):
    """Payment confirmed -> the discount is used; seat withdrawn before payment -> the discount goes back to her."""
    a = on_enrollment(e)
    if a is None:
        return
    if e.status in ("active", "completed"):
        a.status, a.used_at = "used", utcnow()
    elif e.status == "withdrawn":
        a.status, a.enrollment_id = "issued", None


def cancel(a):
    if a.status in ("issued", "reserved"):
        a.status, a.enrollment_id = "cancelled", None


# ---------------------------------------------------------------- the in-tower announcement
def winners(tower, sunday):
    from .models import ContestAward
    return (ContestAward.query.filter(ContestAward.tower == tower, ContestAward.week_start == sunday,
                                      ContestAward.status != "cancelled").order_by(ContestAward.id).all())


def banner(tower, user=None):
    """What the contest banner in Tower 1 / Tower 2 shows: this week's dates, her own progress this week,
    her discounts and last week's winners (first names only)."""
    from .models import Batch, Enrollment, PAID_ENROLLMENT
    sunday = week_start()
    data = {"tower": tower, "sunday": sunday, "end": sunday + timedelta(days=6), "pct": DISCOUNT_PERCENT,
            "max": MAX_WINNERS, "mine": [], "discounts": [], "last": []}
    seen = set()
    for a in winners(tower, sunday - timedelta(days=7)):
        name = a.user.first_name if a.user else ""
        if name and a.user_id not in seen:
            seen.add(a.user_id)
            data["last"].append(name)
    signed_in = user is not None and getattr(user, "is_authenticated", False)
    if not signed_in:
        return data
    data["discounts"] = my_discounts(user)
    try:
        if tower == 1:
            batches = (Batch.query.join(Enrollment).filter(Enrollment.user_id == user.id,
                                                           Enrollment.status.in_(PAID_ENROLLMENT),
                                                           Batch.status.in_(("open", "running", "upcoming"))).all())
            for b in batches:
                rows = course_week(b, sunday, user_ids=[user.id])["rows"]
                if rows:
                    data["mine"].append({"label": b.program.name_ar if _ar() else b.program.name_en, "r": rows[0]})
        else:
            rows = challenges_week(sunday, user_ids=[user.id])["rows"]
            if rows:
                data["mine"].append({"label": None, "r": rows[0]})
    except Exception:       # the banner must never break the tower page
        db.session.rollback()
    return data


def _ar():
    try:
        from .i18n import get_locale
        return get_locale() == "ar"
    except Exception:
        return True
