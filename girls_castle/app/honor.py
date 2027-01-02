"""The wall of honour: celebrate members in front of everyone so they come back and practise.

- celebrate(): called by journey.py when a member earns a celebrated badge, keeps her weekly goal for a milestone
  number of weeks in a row, or moves up to a higher title. Each moment is stored once (models/honor.py).
- wall(): the latest moments, for the honour page and the dashboard card.
- board(): the top of a ranking, never who is at the bottom. The rankings themselves are in app/ranking.py.

Privacy: a member who turns off "show my name on the wall of honour" (profile setting) is left out of both, including
older moments. Only members are listed (not trainers or admins).

Per course, later: pass program_id. Course moments (best presentation, keeping up in a course) are created with
celebrate(user, "presentation", ..., program_id=...) by a trainer.
"""
from datetime import timedelta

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


# ---------------------------------------------------------------- ranking (app/ranking.py, app/honor_groups.py)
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
