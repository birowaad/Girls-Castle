"""Tower 2 (Way to Speak): her achievement as a self-learner, her classmates' progress and the Tower 2 honour board.

Achievement level
    Of the free challenges open to her this week / this month (published, Tower 2, her level or every level, already
    started), how many she finished. Shown on her profile card in Tower 2 with a short label.

Classmates' progress
    The same weekly percentage for every member who shows her name on the wall of honour (profile setting), so they
    can cheer each other on. First name only.

Honour board ("most disciplined" this month)
    Ranked by: weeks of the month with at least one finished challenge (regularity), then challenges finished,
    then her completion rate (finished / open to her), then challenges the trainer reviewed. Only the top is shown;
    each member sees her own place privately (same rules as app/honor.py).
"""
from datetime import timedelta

from .extensions import db
from .models.base import utcnow

TOP_N = 10
CLASSMATES_N = 30
LEVEL_LABELS = ((100, "done"), (75, "close"), (40, "middle"), (1, "started"), (0, "new"))   # ctask.level.*


def period_bounds(period, now=None, offset=0):
    """(start, end) datetimes of this week (Monday start, as journey.week_start) or month; offset=1 = the one before."""
    from .journey import week_start, month_start
    now = now or utcnow()
    if period == "week":
        start = week_start(now) - timedelta(days=7 * offset)
        return start, min(start + timedelta(days=7), now) if offset == 0 else start + timedelta(days=7)
    start = month_start(now)
    end = now
    for _ in range(offset):
        end = start
        start = (start - timedelta(days=1)).replace(day=1)
    return start, end


def _open_challenges(start, end):
    """Free Tower 2 challenges that were open at some point between start and end (already started)."""
    from .models import Challenge
    return (Challenge.query.filter(Challenge.is_published.is_(True), Challenge.program_id.is_(None),
                                   Challenge.starts_on <= end.date(), Challenge.ends_on >= start.date()).all())


def _for_level(challenges, level):
    return [c for c in challenges if c.level in (None, level)]


def _level_of(user):
    from .models import LEVELS
    return (user.profile.english_level if user.profile else None) or LEVELS[0]


def _label(pct):
    return next(code for floor, code in LEVEL_LABELS if pct >= floor)


def _finished(user_ids, challenge_ids):
    """{user_id: [ChallengeEntry finished]} for these challenges."""
    from .models import ChallengeEntry
    out = {}
    if not challenge_ids:
        return out
    q = ChallengeEntry.query.filter(ChallengeEntry.challenge_id.in_(challenge_ids),
                                    ChallengeEntry.status.in_(("done", "reviewed")), ChallengeEntry.done_at.isnot(None))
    if user_ids is not None:
        q = q.filter(ChallengeEntry.user_id.in_(user_ids or [0]))
    for e in q:
        out.setdefault(e.user_id, []).append(e)
    return out


def achievement(user, now=None):
    """Her Tower 2 achievement: {"week": {...}, "month": {...}} with done, open, pct, label."""
    level = _level_of(user)
    out = {}
    for period in ("week", "month"):
        start, end = period_bounds(period, now)
        open_ = _for_level(_open_challenges(start, end), level)
        done = len(_finished([user.id], [c.id for c in open_]).get(user.id, []))
        pct = round(done / len(open_) * 100) if open_ else 0
        out[period] = {"done": done, "open": len(open_), "pct": pct, "label": _label(pct) if open_ else None}
    return out


def _members(user_ids):
    from .models import User
    from .honor import opted_in
    return {u.id: u for u in User.query.filter(User.id.in_(list(user_ids) or [0])) if opted_in(u)}


def first_name(user):
    name = (user.full_name or "").replace("(sample)", "").strip()
    return name.split()[0] if name else "—"


def classmates(now=None, limit=CLASSMATES_N):
    """This week's progress of members who show their name on the wall of honour, best first."""
    start, end = period_bounds("week", now)
    open_ = _open_challenges(start, end)
    done = _finished(None, [c.id for c in open_])
    users = _members(done)
    rows = []
    for uid, entries in done.items():
        u = users.get(uid)
        if not u:
            continue
        mine = _for_level(open_, _level_of(u))
        n = sum(1 for e in entries if e.challenge in mine)
        if not mine or not n:
            continue
        pct = round(n / len(mine) * 100)
        rows.append({"user": u, "name": first_name(u), "done": n, "open": len(mine), "pct": pct})
    rows.sort(key=lambda r: (-r["pct"], -r["done"], r["name"]))
    return rows[:limit]


def honor_board(offset=0, now=None, me=None, limit=TOP_N):
    """The Tower 2 honour board for this month (offset=0) or last month (offset=1)."""
    from .journey import week_start
    start, end = period_bounds("month", now, offset)
    open_ = _open_challenges(start, end)
    finished = _finished(None, [c.id for c in open_])
    # only what was finished during the month counts
    finished = {uid: [e for e in es if start <= e.done_at < end] for uid, es in finished.items()}
    finished = {uid: es for uid, es in finished.items() if es}
    users = _members(finished)
    scored = []
    for uid, es in finished.items():
        u = users.get(uid) or (me if me is not None and me.id == uid else None)
        if not u:
            continue
        mine = _for_level(open_, _level_of(u))
        weeks = len({week_start(e.done_at) for e in es})
        rate = round(len(es) / len(mine) * 100) if mine else 100
        reviewed = sum(1 for e in es if e.status == "reviewed")
        scored.append({"user": u, "name": first_name(u), "weeks": weeks, "done": len(es), "rate": min(rate, 100),
                       "reviewed": reviewed, "listed": uid in users})
    scored.sort(key=lambda r: (-r["weeks"], -r["done"], -r["rate"], -r["reviewed"], r["name"]))
    rows, place, last = [], 0, None
    for i, r in enumerate([s for s in scored if s["listed"]]):
        key = (r["weeks"], r["done"], r["rate"], r["reviewed"])
        if key != last:
            place, last = i + 1, key
        rows.append({**r, "place": place})
    mine = None
    if me is not None:
        own = next((r for r in rows if r["user"].id == me.id), None)
        raw = next((r for r in scored if r["user"].id == me.id), None)
        from .honor import opted_in
        mine = {"listed": opted_in(me), "place": own["place"] if own else None,
                "in_top": bool(own and own["place"] <= limit),
                "row": raw}
    return {"rows": [r for r in rows if r["place"] <= limit], "me": mine, "start": start, "end": end}


def summary(user, now=None):
    """The small Tower 2 card on the learning center: top 3 this month and her place."""
    board = honor_board(now=now, me=user, limit=3)
    return {"top": board["rows"], "me": board["me"]}


def profile_achievements(user, private):
    """What her profile page shows under "achievement level": Tower 2 (to everyone if she shows her name on the
    wall of honour, otherwise only to her and the team) and her paid courses (only to her and the team)."""
    from .honor import opted_in
    out = {"t2": achievement(user) if (private or opted_in(user)) else None, "courses": []}
    if private:
        from .courses.progress import overall
        from .courses.routes import course_progress
        from .courses.tasks import achievement as course_achievement
        for e in user.enrollments:
            p = e.batch.program
            if e.paid and p.modules and all(c["program"].id != p.id for c in out["courses"]):
                cp = course_progress(user.id, p)
                a = course_achievement(user.id, p, cp)
                # the number and label of the whole course, as on her course page (not of the lessons open so far)
                whole = overall(user.id, p, cp["status"])
                out["courses"].append({"program": p, "a": {**a, "pct": whole["pct"], "level": whole["level"]}})
    return out
