"""The groups on the wall of honour: every member sees who is moving forward, and each one is ranked beside members on
the same plan, so free members never compete with course students (who earn points from daily tasks).

- "castle": the members who are not in a running paid course now, by their castle points this month (ranking.castle_points).
- one group for each running paid batch, by the points of that course only (ranking.course_points, the same number as the
  course's own ranking page, which stays as it is and is only for its students).
- goal(): one bar that everybody's points fill together this week (Saturday to Friday).

Privacy
- a course student's name leaves her course only when she agreed for this batch (Enrollment.show_points, off until then)
  and her name is not hidden from the wall (MemberProfile.show_on_honor). The places are counted among those who agreed.
- without that, a course shows only the rounded percentages of courses/pulse.py;
- only the top places, never who is last nor how many students a course has.

The heavy counting is kept for CACHE_SECONDS for everyone; names are checked again on every page, so a member who hides
hers disappears at once.
"""
import time
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import func

from .extensions import db
from .honor import TOP_N, board, month_bounds
from .models.base import utcnow
from .ranking import COURSE_TOP, castle_points, course_points

CACHE_SECONDS = 300
GOAL_MIN = 100          # points; the goal of a very quiet week


def week_start(now=None):
    """Saturday 00:00 of this week in the platform's day, as UTC."""
    from .courses.tasks import LOCAL_OFFSET, local_day
    day = local_day(now or utcnow())
    day -= timedelta(days=(day.weekday() - 5) % 7)
    return datetime(day.year, day.month, day.day) - LOCAL_OFFSET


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
        courses.append({"batch": b.id, "ids": set(ids), "points": course_points(b, ids), "pulse": pulses.get(b.id)})
    return {"castle": {u: p for u, p in castle_points(month_bounds(now=now)[0], now).items()
                       if u in members and u not in in_course},
            "castle_ids": members - in_course, "courses": courses, "week": week, "goal": min(100, int(100 * done / target))}


def _data(now):
    if current_app.testing:
        return _collect(now)
    box = current_app.extensions.setdefault("honor_groups", {})
    if not box or time.monotonic() - box["at"] > CACHE_SECONDS:
        box.update(data=_collect(now), at=time.monotonic())
    return box["data"]


def _shown(user_ids, batch_id=None):
    """Those whose name may appear in this group now."""
    from .models import Enrollment, MemberProfile, PAID_ENROLLMENT
    q = db.session.query(MemberProfile.user_id).filter(MemberProfile.show_on_honor.is_(True))
    if batch_id:
        q = q.join(Enrollment, Enrollment.user_id == MemberProfile.user_id).filter(
            Enrollment.batch_id == batch_id, Enrollment.show_points.is_(True), Enrollment.status.in_(PAID_ENROLLMENT))
    return {u for u, in q if u in user_ids}


def _top(points, shown, limit, me):
    """honor.board() of the names that may show, loading only the users it needs."""
    values = {u: p for u, p in points.items() if u in shown and p >= 1}
    if len(values) > limit:
        cutoff = sorted(values.values(), reverse=True)[limit - 1]
        values = {u: p for u, p in values.items() if p >= cutoff or (me and u == me.id)}
    return board(values, limit=limit, me=me)


def groups(viewer, now=None):
    """[{"key", "batch" (None = the castle), "rows", "me", "mine", "agreed", "points", "pulse"}], her own group first.
    mine: she belongs to this group. agreed: her points show to everyone. points: hers, private to her."""
    from .models import Batch, Enrollment
    data = _data(now or utcnow())
    me = viewer if viewer.has_role("member") else None
    out = []
    mine = bool(me and me.id in data["castle_ids"])
    b = _top(data["castle"], _shown(data["castle"]), TOP_N, me if mine else None)
    out.append(dict(b, key="castle", batch=None, mine=mine, agreed=True, pulse=None,
                    points=data["castle"].get(viewer.id, 0)))
    for c in data["courses"]:
        batch = db.session.get(Batch, c["batch"])
        if batch is None:
            continue
        mine = bool(me and me.id in c["ids"])
        agreed = bool(mine and Enrollment.query.filter_by(user_id=me.id, batch_id=batch.id, show_points=True).first())
        b = _top(c["points"], _shown(c["ids"], batch.id), COURSE_TOP, me if agreed else None)
        if b["rows"] or c["pulse"] or mine:
            out.append(dict(b, key=f"b{batch.id}", batch=batch, mine=mine, agreed=agreed, pulse=c["pulse"],
                            points=c["points"].get(viewer.id, 0)))
    return sorted(out, key=lambda g: not g["mine"])


def goal(viewer, now=None):
    """{"pct": the castle's goal this week, "mine": the points she added}."""
    data = _data(now or utcnow())
    return {"pct": data["goal"], "mine": data["week"].get(viewer.id, 0)}


# ---------------------------------------------------------------- 👏
def clap(sender, receiver_id, now=None):
    """Cheer a member whose name shows in a group: once a day for each member. True when it is new. The caller commits."""
    from .courses.tasks import local_day
    from .models import HonorClap
    if receiver_id == sender.id or not any(r["user"].id == receiver_id for g in groups(sender, now) for r in g["rows"]):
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
