"""The two indicators on her course page.

Daily tasks (daily): how much of today's tasks she has done, and the days of this week (Saturday to Friday). A task
belongs to the day it opened (Riyadh day), like "today's tasks" (tasks.py); one she finishes later still fills its day.

The whole course (overall): every week of the course weighs the same (a six-week course: one sixth each), filled by the
share of that week's tasks she has done. Weeks still ahead count as zero, so the number only reaches 100% at the end
of the course, once everything is done. A week that ended without any task is left out. Lessons outside the weekly plan
join the week they opened in; those with no date, or older than the batch, join week 1.
Courses without a batch (the free self-paced ones) have no weeks: the number is the share of open lessons she has done.

Nothing here writes to the database.
"""
from datetime import timedelta

from ..models.base import utcnow
from .tasks import LEVELS, local_day
from .week_plan import SAT_FIRST, load, plan_batch, week_saturday


def _pct(done, total):
    """Rounded down, so 100 always means everything; one finished task never shows as 0."""
    return max(1, int(100 * done / total)) if total and done else 0


def _level(pct):
    return next(code for floor, code in LEVELS if pct >= floor)


def _lessons(program):
    return [ls for m in program.modules for ls in m.lessons]


def daily(program, status, now=None):
    """status: {lesson_id: "started" | "completed"}. None when the course opens nothing by day, otherwise
    {"today": {"done", "total", "pct"}, "week": the same for this week so far, "pct", "level", "of": "today" | "week",
     "days": [{"weekday", "done", "total", "state": "full" | "part" | "none" | "empty" | "ahead", "is_today"}]}.
    "pct" is today's, or this week's on a day without new tasks ("of" says which)."""
    today = local_day(now or utcnow())
    dated = [ls for ls in _lessons(program) if ls.publish_at and ls.is_released()]
    if not dated:
        return None
    saturday = week_saturday(today)
    days = []
    for i, weekday in enumerate(SAT_FIRST):
        day = saturday + timedelta(days=i)
        rows = [ls for ls in dated if local_day(ls.publish_at) == day]
        done = sum(1 for ls in rows if status.get(ls.id) == "completed")
        state = ("ahead" if day > today else "empty" if not rows else "full" if done == len(rows)
                 else "part" if done else "none")
        days.append({"weekday": weekday, "done": done, "total": len(rows), "state": state, "is_today": day == today})

    def count(rows):
        done, total = sum(d["done"] for d in rows), sum(d["total"] for d in rows)
        return {"done": done, "total": total, "pct": _pct(done, total)}
    out = {"today": count([d for d in days if d["is_today"]]), "week": count(days), "days": days}
    out["of"] = "today" if out["today"]["total"] else "week"
    out["pct"] = out[out["of"]]["pct"]
    out["level"] = _level(out["pct"])
    return out


def _batch(user_id, program):
    """The batch her course weeks follow: hers (the newest paid one), or the plan's for the team and trainers."""
    from ..models import Batch, Enrollment, PAID_ENROLLMENT
    return (Batch.query.join(Enrollment, Enrollment.batch_id == Batch.id)
            .filter(Batch.program_id == program.id, Enrollment.user_id == user_id,
                    Enrollment.status.in_(PAID_ENROLLMENT))
            .order_by(Batch.start_date.desc()).first()) or plan_batch(program)


def overall(user_id, program, status, now=None, batch=None):
    """batch: the batch her weeks follow, when the caller already knows it.
    {"pct", "level", "done", "total" (open tasks), "current": week number or None,
        "weeks": [{"week", "done", "total", "pct", "state": "past" | "current" | "ahead"}]}  (weeks = [] without a batch)."""
    lessons = _lessons(program)
    opened = [ls for ls in lessons if ls.is_released()]
    done = sum(1 for ls in opened if status.get(ls.id) == "completed")
    out = {"done": done, "total": len(opened), "pct": _pct(done, len(opened)), "weeks": [], "current": None}
    batch = None if program.is_free else batch or _batch(user_id, program)
    if batch and batch.start_date:
        n_weeks, first = load(program)["weeks"], week_saturday(batch.start_date)
        today = local_day(now or utcnow())
        # 0 before the course starts, n_weeks + 1 or more after it ends
        this_week = (today - first).days // 7 + 1 if today >= batch.start_date else 0

        def week_of(ls):
            if ls.week_no:
                n = ls.week_no
            elif ls.publish_at and not ls.is_held():
                n = (local_day(ls.publish_at) - first).days // 7 + 1
            else:
                n = 1
            return max(1, min(n_weeks, n))
        for n in range(1, n_weeks + 1):
            # tasks of a week still to come (or not finished yet) count from the start, so opening them never lowers
            # the number; lessons waiting for a date outside the plan do not count until they get one
            rows = [ls for ls in lessons if week_of(ls) == n and
                    (ls.is_released() or (n >= this_week and (ls.week_no or not ls.is_held())))]
            d = sum(1 for ls in rows if status.get(ls.id) == "completed")
            out["weeks"].append({"week": n, "done": d, "total": len(rows), "pct": _pct(d, len(rows)),
                                 "state": "past" if n < this_week else "current" if n == this_week else "ahead"})
        counted = [w for w in out["weeks"] if w["total"] or w["state"] != "past"]
        share = sum(w["done"] / w["total"] for w in counted if w["total"])
        complete = bool(counted) and all(w["total"] and w["done"] == w["total"] for w in counted)
        out["pct"] = 100 if complete else min(99, _pct(share, len(counted)))
        out["current"] = this_week if 1 <= this_week <= n_weeks else None
    out["level"] = _level(out["pct"])
    return out
