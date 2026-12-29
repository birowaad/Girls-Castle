"""The contests: 20% off a course.

Tower 1 = the course contest (مسابقة الكورس), over the whole course (the batch, from its first day to its last): ONE
winner per batch, the student with the most points (Abeer 2026-12-22; it replaces "up to 3 winners, the fastest and most
careful"). The points are the ones of the course ranking (ranking.course_points): lessons, tasks, challenges and live
sessions of the course. The admin announces her when the course ends; if two share the top, the admin chooses.

Tower 2 = the weekly contest (مسابقة الأسبوع) on the free challenges, for the fastest, most committed and careful.
Its conditions (from Abeer's A2 course's Telegram post):
  1. finish ALL the week's recorded exercises and be the first to send them complete,
  2. send them carefully (quality), without rushing or cutting corners,
  3. attend ALL the week's live sessions on time,
  4. take part and interact during the sessions.
The contest is about one week only (Sunday to Saturday, like the weekly challenge plan), so a member who joined
late can still win. The admin picks up to 3 winners a week.

What the platform checks by itself in Tower 2 (Way to Speak): (1) every published weekly challenge of that week is finished, and when; (3) she joined
  every live room of those challenges (and the grammar trainer's live lesson) within ON_TIME_MINUTES of its start.
(2) and (4) are the trainer's judgement: the admin confirms them when she picks the winners.

The prize: Tower 1 = 20% off her next course; Tower 2 = 20% off joining a Tower 1 course (models/contest.py).
"""
import secrets
from datetime import date, datetime, timedelta

from .extensions import db
from .models.base import utcnow

DISCOUNT_PERCENT = 20
MAX_WINNERS = {1: 1, 2: 3}      # per tower: one per course (Tower 1), up to 3 per week (Tower 2)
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
                eligible=exercises_ok and live_ok == live_total and (total + live_total) > 0, **(extra or {}))


def _sort(rows):
    """Eligible first, fastest first; then the closest ones (most done)."""
    far = datetime.max
    rows.sort(key=lambda r: (not r["eligible"], r["finished_at"] or far, -(r["done"] + r["live_ok"]),
                             r["user"].full_name.lower()))
    for i, r in enumerate(r for r in rows if r["eligible"]):
        r["place"] = i + 1
    return rows


# ---------------------------------------------------------------- Tower 1: the course contest (مسابقة الكورس)
def course_window(batch, now=None):
    """(start, end) of a batch's course contest: from the first day of the batch to today, or to the day after its
    last day once the course has ended."""
    now = now or utcnow()
    first = batch.start_date or now.date()
    start = datetime(first.year, first.month, first.day)
    end = now
    if batch.end_date:
        last = datetime(batch.end_date.year, batch.end_date.month, batch.end_date.day) + timedelta(days=1)
        end = min(now, last)
    return start, max(end, start)


def contest_key(batch):
    """The date an award of this batch's course contest is filed under (ContestAward.week_start is required)."""
    return batch.start_date or date.today()


def course_contest(batch, user_ids=None):
    """Every paid student of the batch with her course points, most points first. `place` is shared by equal points, and
    only a student with points has one. Her exercises and live sessions so far are there to explain the number."""
    from .ranking import course_points
    from .models import Enrollment, LessonProgress, Session, Attendance, PAID_ENROLLMENT
    start, end = course_window(batch)
    lessons = [ls for m in batch.program.modules for ls in m.lessons
               if ls.publish_at is None or ls.publish_at < end]
    ids = [ls.id for ls in lessons]
    sessions = Session.query.filter(Session.batch_id == batch.id, Session.starts_at <= end).all()
    q = Enrollment.query.filter(Enrollment.batch_id == batch.id, Enrollment.status.in_(PAID_ENROLLMENT))
    if user_ids is not None:
        q = q.filter(Enrollment.user_id.in_(list(user_ids) or [0]))
    rows, enrolled = [], q.all()
    points = course_points(batch, [e.user_id for e in enrolled])
    for e in enrolled:
        prog = (LessonProgress.query.filter(LessonProgress.user_id == e.user_id, LessonProgress.lesson_id.in_(ids or [0]),
                                            LessonProgress.status == "completed").all())
        present = {a.session_id: a.status for a in Attendance.query.filter(
            Attendance.user_id == e.user_id, Attendance.session_id.in_([s.id for s in sessions] or [0]))}
        on_time = sum(1 for s in sessions if present.get(s.id) == "present")
        late = sum(1 for s in sessions if present.get(s.id) == "late")
        tasks = [p for p in prog if p.lesson.kind == "task" and p.submission]
        rows.append(_row(e.user, len(prog), len(ids), max((p.completed_at for p in prog if p.completed_at), default=None),
                         on_time, len(sessions), {"late": late, "tasks": tasks, "points": points[e.user_id]}))
    rows.sort(key=lambda r: (-r["points"], r["user"].full_name.lower()))
    for r in rows:
        r["place"] = 1 + sum(1 for o in rows if o["points"] > r["points"]) if r["points"] else None
    return {"tower": 1, "batch": batch, "start": batch.start_date, "end": batch.end_date, "lessons": lessons,
            "sessions": sessions, "ended": bool(batch.end_date and batch.end_date < date.today()), "rows": rows}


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
    """Give the winners their discount. Returns the new awards (winners already awarded are skipped).
    The caller commits."""
    from flask import url_for
    from .models import ContestAward
    from .services import notify
    out = []
    for uid in list(dict.fromkeys(user_ids))[:MAX_WINNERS[tower]]:
        q = ContestAward.query.filter_by(user_id=uid, tower=tower, batch_id=batch.id if batch else None)
        exists = (q if tower == 1 else q.filter_by(week_start=sunday)).filter(ContestAward.status != "cancelled").first()
        if exists:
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
        if a.usable_for(e.batch) and (e.discount_percent or 0) < a.percent and not on_enrollment(e):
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


def batch_winners(batch):
    """The course contest's winners of one batch (Tower 1)."""
    from .models import ContestAward
    return (ContestAward.query.filter(ContestAward.tower == 1, ContestAward.batch_id == batch.id,
                                      ContestAward.status != "cancelled").order_by(ContestAward.id).all())


def _last_course_winners():
    """First names of the winners of the latest course contest that has winners."""
    from .models import ContestAward
    a = (ContestAward.query.filter(ContestAward.tower == 1, ContestAward.batch_id.isnot(None),
                                   ContestAward.status != "cancelled").order_by(ContestAward.created_at.desc()).first())
    return batch_winners(a.batch) if a and a.batch else []


def banner(tower, user=None):
    """What the contest banner in Tower 1 / Tower 2 shows: this week's dates, her own progress this week,
    her discounts and last week's winners (first names only)."""
    from .models import Batch, Enrollment, PAID_ENROLLMENT
    sunday = week_start()
    data = {"tower": tower, "sunday": sunday, "end": sunday + timedelta(days=6), "pct": DISCOUNT_PERCENT,
            "max": MAX_WINNERS[tower], "mine": [], "discounts": [], "last": []}
    seen = set()
    for a in (_last_course_winners() if tower == 1 else winners(tower, sunday - timedelta(days=7))):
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
                rows = course_contest(b, user_ids=[user.id])["rows"]
                if rows and rows[0]["total"] + rows[0]["live_total"] + rows[0]["points"]:      # nothing to count yet: no line
                    data["mine"].append({"label": b.program.name_ar if _ar() else b.program.name_en, "r": rows[0],
                                         "start": b.start_date, "end": b.end_date})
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
