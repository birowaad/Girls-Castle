"""The groups on the wall of honour: every member sees who is moving forward, and each one is ranked beside members on
the same plan, so free members never compete with course students (who earn points from daily tasks).

- "castle": the members who are not in a running paid course now, by their castle points this month (ranking.castle_points).
- one group for each running paid batch, by the points of that course only (ranking.course_points, the same number as the
  course's own ranking page, which stays as it is and is only for its students).
- every name shows her points and her practice hours; each member chooses which of the two orders the lists (ORDERS).
- most_practice(): the whole castle in one list by practice hours (the full ranking is on /my-castle/ranking).
- goal(): one bar that everybody's points fill together this week (Saturday to Friday).

Privacy
- a course student's name leaves her course only when she agreed for this batch (Enrollment.show_points, off until then)
  and her name is not hidden from the wall (MemberProfile.show_on_honor). The places are counted among those who agreed.
- her hours in the course need the same agreement (Enrollment.show_hours): students who agreed before hours were shown
  are asked again, and until then only their points show and they are not in the order by hours.
- without that, a course shows only the rounded percentages of courses/pulse.py;
- only the top places, never who is last nor how many students a course has.

The heavy counting is kept for CACHE_SECONDS for everyone; names are checked again on every page, so a member who hides
hers disappears at once.
"""
import time
from datetime import timedelta

from flask import current_app
from sqlalchemy import func

from .extensions import db
from .honor import TOP_N, board
from .journey import month_start, week_start
from .models.base import utcnow
from .ranking import COURSE_TOP, castle_minutes, castle_points, course_minutes, course_points, standing, unnamed

CACHE_SECONDS = 300
ORDERS = ("points", "hours")
GOAL_MIN = 100          # points; the goal of a very quiet week


def running_batches(now=None):
    from .courses.tasks import local_day
    from .models import Batch, Program
    from .my_courses import LIVE_BATCH
    today = local_day(now or utcnow())
    return (Batch.query.join(Program).filter(Program.is_published.is_(True), Program.tower != 2,
                                             Batch.status.in_(LIVE_BATCH), Batch.start_date <= today, Batch.end_date >= today)
            .order_by(Batch.start_date, Batch.id).all())


def _collect(now):
    """Plain data, the same for every viewer."""
    from .courses.pulse import _cached, _students
    from .models import Enrollment, Role, User
    from .towers import tower_open
    batches = running_batches(now) if tower_open(1) else []
    members = {uid for uid, in db.session.query(User.id).join(Role, Role.id == User.role_id).filter(Role.name == "member")}
    in_course = {uid for uid, in db.session.query(Enrollment.user_id).filter(
        Enrollment.status == "active", Enrollment.batch_id.in_([b.id for b in batches] or [0]))}
    start = week_start(now)
    week = {u: p for u, p in castle_points(start, now).items() if u in members}
    both = sum(p for u, p in castle_points(start - timedelta(days=7), now).items() if u in members)
    done, before = sum(week.values()), max(0, both - sum(week.values()))
    target = max(GOAL_MIN, before * 11 / 10)           # a little more than last week
    pulses = {p["id"]: p for p in _cached(now)} if batches else {}
    courses = []
    for b in batches:
        ids = _students(b)
        courses.append({"batch": b.id, "ids": set(ids), "points": course_points(b, ids), "hours": course_minutes(b, ids, now),
                        "pulse": pulses.get(b.id)})
    month = month_start(now)
    free = members - in_course
    points, hours = castle_points(month, now), castle_minutes(month, now)
    return {"castle": {"points": {u: p for u, p in points.items() if u in free},
                       "hours": {u: m for u, m in hours.items() if u in free}},
            "all": {"points": points, "hours": hours, "start": month},
            "castle_ids": free, "courses": courses, "week": week, "goal": min(100, int(100 * done / target))}


def _data(now):
    if current_app.testing:
        return _collect(now)
    box = current_app.extensions.setdefault("honor_groups", {})
    if not box or time.monotonic() - box["at"] > CACHE_SECONDS:
        box.update(data=_collect(now), at=time.monotonic())
    return box["data"]


def _shown(user_ids, batch_id=None, agreed="show_points"):
    """Those whose name may appear in this group now."""
    from .models import Enrollment, MemberProfile, PAID_ENROLLMENT
    q = db.session.query(MemberProfile.user_id).filter(MemberProfile.show_on_honor.is_(True))
    if batch_id:
        q = q.join(Enrollment, Enrollment.user_id == MemberProfile.user_id).filter(
            Enrollment.batch_id == batch_id, Enrollment.show_points.is_(True), getattr(Enrollment, agreed).is_(True), Enrollment.status.in_(PAID_ENROLLMENT))
    return {u for u, in q if u in user_ids}


def _top(points, shown, limit, me):
    """honor.board() of the names that may show, loading only the users it needs."""
    values = {u: p for u, p in points.items() if u in shown and p >= 1}
    if len(values) > limit:
        cutoff = sorted(values.values(), reverse=True)[limit - 1]
        values = {u: p for u, p in values.items() if p >= cutoff or (me and u == me.id)}
    return board(values, limit=limit, me=me)


def _rows(group, shown_hours):
    """The board's rows with both numbers: {"place", "user", "points", "hours" (minutes; None = she keeps them private)}."""
    return [{"place": r["place"], "user": r["user"], "points": group["points"].get(r["user"].id, 0),
             "hours": group["hours"].get(r["user"].id, 0) if r["user"].id in shown_hours else None}
            for r in group["board"]["rows"]]


def groups(viewer, now=None, by="points"):
    """[{"key", "batch" (None = the castle), "rows", "me", "mine", "agreed", "ask_hours", "points", "hours", "pulse"}],
    her own group first. by: the order, "points" or "hours" (minutes). mine: she belongs to this group. agreed: her points
    show to everyone. ask_hours: she agreed before hours were part of it. points / hours: hers, private to her."""
    from .models import Batch, Enrollment
    data = _data(now or utcnow())
    me = viewer if viewer.has_role("member") else None
    out = []
    mine = bool(me and me.id in data["castle_ids"])
    c = data["castle"]
    shown = _shown(data["castle_ids"])
    b = _top(c[by], shown, TOP_N, me if mine else None)
    out.append(dict(key="castle", batch=None, rows=_rows(dict(c, board=b), shown), me=b["me"], mine=mine, agreed=True,
                    ask_hours=False, pulse=None, points=c["points"].get(viewer.id, 0), hours=c["hours"].get(viewer.id, 0)))
    for c in data["courses"]:
        batch = db.session.get(Batch, c["batch"])
        if batch is None:
            continue
        mine = bool(me and me.id in c["ids"])
        seat = Enrollment.query.filter_by(user_id=me.id, batch_id=batch.id).first() if mine else None
        agreed = bool(seat and seat.show_points)
        with_hours = _shown(c["ids"], batch.id, "show_hours")
        shown = with_hours if by == "hours" else _shown(c["ids"], batch.id)
        b = _top(c[by], shown, COURSE_TOP, me if me and me.id in shown else None)
        if b["rows"] or c["pulse"] or mine:
            out.append(dict(key=f"b{batch.id}", batch=batch, rows=_rows(dict(c, board=b), with_hours), me=b["me"], mine=mine,
                            agreed=agreed, ask_hours=agreed and not seat.show_hours, pulse=c["pulse"],
                            points=c["points"].get(viewer.id, 0), hours=c["hours"].get(viewer.id, 0)))
    return sorted(out, key=lambda g: not g["mine"])


def most_practice(viewer, limit=5, now=None):
    """The members who practised most this month in the whole castle, course students included: ranking.standing()."""
    now = now or utcnow()
    a = _data(now)["all"]
    me = viewer if viewer.has_role("member") else None
    return dict(standing(a["points"], a["hours"], me, "hours", limit, unnamed(now)), start=a["start"])


def goal(viewer, now=None):
    """{"pct": the castle's goal this week, "mine": the points she added}."""
    data = _data(now or utcnow())
    return {"pct": data["goal"], "mine": data["week"].get(viewer.id, 0)}


# ---------------------------------------------------------------- 👏
def clap(sender, receiver_id, now=None):
    """Cheer a member whose name shows in a group: once a day for each member. True when it is new. The caller commits."""
    from .courses.tasks import local_day
    from .models import HonorClap
    if receiver_id == sender.id or not any(
            r["user"].id == receiver_id for by in ORDERS for g in groups(sender, now, by) for r in g["rows"]):
        return None
    day = local_day(now or utcnow())
    if HonorClap.query.filter_by(sender_id=sender.id, receiver_id=receiver_id, day=day).first():
        return False
    db.session.add(HonorClap(sender_id=sender.id, receiver_id=receiver_id, day=day))
    return True


def claps(viewer, now=None):
    """({member: 👏 she received this week}, the members the viewer cheered today)."""
    from .courses.tasks import LOCAL_OFFSET, local_day
    from .models import HonorClap
    now = now or utcnow()
    first = (week_start(now) + LOCAL_OFFSET).date()
    counts = dict(db.session.query(HonorClap.receiver_id, func.count(HonorClap.id)).filter(HonorClap.day >= first)
                  .group_by(HonorClap.receiver_id).all())
    today = {u for u, in db.session.query(HonorClap.receiver_id).filter_by(sender_id=viewer.id, day=local_day(now))}
    return counts, today
