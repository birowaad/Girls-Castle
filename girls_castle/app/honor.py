"""The wall of honour and the monthly ranking: celebrate members in front of everyone so they come back and practise.

- celebrate(): called by journey.py when a member earns a celebrated badge, keeps her weekly goal for a milestone
  number of weeks in a row, or moves up to a higher title. Each moment is stored once (models/honor.py).
- wall(): the latest moments, for the honour page and the dashboard card.
- leaderboard(): practice minutes this month (or last month), top members only. It only ever shows the top of the
  list, never who is at the bottom, and each member sees her own place privately.

Privacy: a member who turns off "show my name on the wall of honour" (profile setting) is left out of both, including
older moments. Only members are listed (not trainers or admins).

Per course, later: pass program_id. Course moments (best presentation, keeping up in a course) are created with
celebrate(user, "presentation", ..., program_id=...) by a trainer, and leaderboard(program_id=...) ranks by the
course's own live sessions.
"""
from datetime import timedelta

from sqlalchemy import func

from .extensions import db
from .models.base import utcnow

CELEBRATED_BADGES = ("active_participant", "consistency_champion", "speaking_hours_10", "speaking_hours_50")
STREAK_MILESTONES = (4, 8, 12, 26, 52)          # weeks in a row with the weekly goal reached
CELEBRATED_RANKS = ("voice", "knight", "princess", "queen")
WALL_DAYS = 60
TOP_N = 10


def opted_in(user):
    pr = user.profile
    return bool(pr and pr.show_on_honor and user.is_active and user.has_role("member"))


def celebrate(user, kind, code, program_id=None, note=None):
    """Store one moment (once). Returns the new Celebration, or None if it already exists / she is not a member."""
    from .models import Celebration
    if not (user.profile and user.has_role("member")):
        return None
    code = str(code)
    if Celebration.query.filter_by(user_id=user.id, kind=kind, code=code, program_id=program_id).first():
        return None
    c = Celebration(user_id=user.id, kind=kind, code=code, program_id=program_id,
                    scope="course" if program_id else "platform", note=note)
    db.session.add(c)
    return c


def check_streak(user, streak):
    """Celebrate the streak milestones she has reached (each one once)."""
    for n in STREAK_MILESTONES:
        if streak >= n:
            celebrate(user, "streak", n)


def _visible(q):
    from .models import User, MemberProfile, Role, Celebration
    return (q.join(User, Celebration.user_id == User.id).join(MemberProfile, MemberProfile.user_id == User.id)
            .join(Role, User.role_id == Role.id)
            .filter(Celebration.is_hidden.is_(False), User.is_active_account.is_(True), Role.name == "member",
                    MemberProfile.show_on_honor.is_(True)))


def wall(limit=24, program_id=None, days=WALL_DAYS):
    from .models import Celebration
    q = _visible(Celebration.query).filter(Celebration.created_at >= utcnow() - timedelta(days=days))
    q = q.filter(Celebration.program_id == program_id) if program_id else q.filter(Celebration.program_id.is_(None))
    return q.order_by(Celebration.created_at.desc()).limit(limit).all()


def describe(c):
    """Translation key + params for one moment (the template renders it)."""
    if c.kind == "badge":
        from .models import Achievement
        a = Achievement.query.filter_by(code=c.code).first()
        return "honor.kind.badge", {"badge": a}
    if c.kind == "streak":
        return "honor.kind.streak", {"n": c.code}
    if c.kind == "days":
        return "honor.kind.days", {"n": c.code}
    if c.kind == "rank":
        return "honor.kind.rank", {"rank": c.code}
    return "honor.kind." + c.kind, {}


# ---------------------------------------------------------------- ranking
def month_bounds(offset=0, now=None):
    """Start and end of this month (offset=0) or last month (offset=1)."""
    now = now or utcnow()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = now
    for _ in range(offset):
        end = start
        start = (start - timedelta(days=1)).replace(day=1)
    return start, end


def _minutes_by_user(start, end, program_id=None):
    """{user_id: practice minutes} between start and end, counted the same way as her own practice time:
    live sessions she attended, events she joined or hosted outside a castle room, and measured voice-room time."""
    from .models import Attendance, Session, Event, EventRSVP, VoiceSession, Batch
    from .services import PRESENT
    out = {}

    def add(uid, m):
        out[uid] = out.get(uid, 0) + (m or 0)

    q = (db.session.query(Attendance.user_id, func.sum(func.coalesce(Session.duration_minutes, 60)))
         .join(Session, Attendance.session_id == Session.id)
         .filter(Attendance.status.in_(PRESENT), Session.starts_at >= start, Session.starts_at < end))
    if program_id:
        q = q.join(Batch, Session.batch_id == Batch.id).filter(Batch.program_id == program_id)
    for uid, m in q.group_by(Attendance.user_id):
        add(uid, m)
    if program_id:      # a course ranks only by its own live sessions
        return out
    events = Event.query.filter(Event.room_id.is_(None), Event.starts_at >= start, Event.starts_at < end).all()
    if events:
        ids = [e.id for e in events]
        seen = {}
        for e in events:
            seen.setdefault(e.created_by_id, set()).add(e.id)
        for eid, uid in db.session.query(EventRSVP.event_id, EventRSVP.user_id).filter(EventRSVP.event_id.in_(ids)):
            seen.setdefault(uid, set()).add(eid)
        dur = {e.id: e.duration_minutes or 45 for e in events}
        for uid, eids in seen.items():
            add(uid, sum(dur[i] for i in eids))
    for uid, s in (db.session.query(VoiceSession.user_id, func.sum(VoiceSession.seconds))
                   .filter(VoiceSession.started_at >= start, VoiceSession.started_at < end, VoiceSession.seconds > 0)
                   .group_by(VoiceSession.user_id)):
        add(uid, (s or 0) / 60)
    return out


def leaderboard(offset=0, program_id=None, limit=TOP_N, me=None):
    """Top members by practice minutes in a month. Returns {rows: [{place, user, minutes}], me: {...} or None}.
    Members who opted out are skipped (the others close the gap); ties share a place."""
    start, end = month_bounds(offset)
    out = board({u: int(m) for u, m in _minutes_by_user(start, end, program_id).items()}, limit, me, value="minutes")
    return dict(out, start=start, end=end)


def board(values, limit=TOP_N, me=None, value="points"):
    """A ranking from {user_id: whole number}: {"rows": the top places [{place, user, <value>}], "me": her own line or
    None}. Members who opted out are skipped, and her place is told only when it is one of the top ones."""
    from .models import User
    values = {u: v for u, v in values.items() if v >= 1}
    users = {u.id: u for u in User.query.filter(User.id.in_(list(values) or [0]))}
    ranked = sorted(((uid, v) for uid, v in values.items() if uid in users and opted_in(users[uid])),
                    key=lambda x: (-x[1], users[x[0]].full_name))
    rows, place, last = [], 0, None
    for i, (uid, v) in enumerate(ranked):
        if v != last:
            place, last = i + 1, v
        rows.append({"place": place, "user": users[uid], value: v})
    mine = None
    if me is not None:
        own, have = next((r for r in rows if r["user"].id == me.id), None), values.get(me.id, 0)
        top = rows[:limit]
        cutoff = top[-1][value] if len(top) >= limit else 0
        mine = {"listed": opted_in(me), value: have, "place": own["place"] if own else None,
                "in_top": bool(own and own["place"] <= limit),
                "to_top": max(1, cutoff - have + 1) if len(top) >= limit else 0}
    return {"rows": [r for r in rows if r["place"] <= limit], "me": mine}
