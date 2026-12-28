"""Her weekly achievement: one point per week, drawn as a small line on her profile and dashboard.

It replaces the lists of finished tasks there, which grew with every task. The full record stays on "What I have done"
(/my-castle/done, app/done_log.py).

In a paid course the points are the course's weeks (six, unless the weekly plan says otherwise) and their percentages
are the ones on the course page (app/courses/progress.py overall). A member without a course that is running, or that
ended in the last six weeks, gets the last six calendar weeks (Saturday to Friday) with how much she finished in each:
there is no fixed number of tasks to take a percentage of.

Private: the callers show it only to the member herself and the team. Read only.
"""
from datetime import date, timedelta

from .courses.tasks import local_day
from .courses.week_plan import week_saturday
from .models.base import utcnow

WEEKS = 6
LOG_LIMIT = 500       # more than anyone finishes in six weeks


def _chart(points, **more):
    """points: [{"value": number or None (nothing to draw), "y": 0..100, ...}]. Adds the line: one piece for every run of
    neighbouring weeks with a value, in a box 100 wide per week and 100 high. Marks the points whose number goes below."""
    lines, run = [], []
    for i, p in enumerate(points + [{"value": None}]):
        if p["value"] is not None:
            run.append(f"{i * 100 + 50},{100 - p['y']}")
            continue
        if len(run) > 1:
            lines.append(" ".join(run))
        run = []
    for before, p, after in zip([None] + points, points, points[1:] + [None]):
        near = [q["y"] for q in (before, after) if q and q["value"] is not None]
        # in a dip the line comes down on the number, so the number goes under the dot when there is room for it
        p["below"] = p["value"] is not None and p["y"] >= 35 and bool(near) and min(near) > p["y"]
    return {"points": points, "lines": lines, "now": next((p for p in points if p["state"] == "current"), None), **more}


def _course_chart(user, card, now):
    from .courses.progress import overall
    whole = overall(user.id, card["program"], card["progress"]["status"], now, batch=card["batch"])
    points = [{"n": w["week"], "state": w["state"], "done": w["done"], "total": w["total"], "y": w["pct"],
               "value": w["pct"] if w["total"] and (w["state"] != "ahead" or w["done"]) else None}
              for w in whole["weeks"]]
    return _chart(points, kind="course", program=card["program"], any=True) if points else None


def _calendar_chart(user, now):
    from .tower2_courses import achievement_log
    this = week_saturday(local_day(now))
    starts = [this - timedelta(days=7 * i) for i in reversed(range(WEEKS))]
    counts = dict.fromkeys(starts, 0)
    for r in achievement_log(user, limit=LOG_LIMIT):
        start = week_saturday(local_day(r["when"]))
        if start in counts:
            counts[start] += 1
    top = max(counts.values()) or 1
    points = [{"start": s, "state": "current" if s == this else "past", "done": n, "total": None, "value": n,
               "y": round(100 * n / top)} for s, n in counts.items()]
    return _chart(points, kind="calendar", program=None, any=any(counts.values()))


def charts(user, now=None, today=None):
    """One chart per course she is in now (usually one), otherwise the course she has just finished, otherwise the last
    six calendar weeks. [{"kind": "course" | "calendar", "program", "any": she has something to show,
      "points": [{"state": "past" | "current" | "ahead", "value", "y", "done", "total", "n" or "start"}],
      "lines": [svg points], "now": the current week's point or None}]"""
    from .my_courses import tower1
    now, today = now or utcnow(), today or date.today()
    mine = tower1(user, today)
    ready = [c for c in mine["current"] if c["progress"]]
    if not ready:
        ready = [c for c in mine["previous"] if c["progress"] and c["paid"]
                 and c["batch"].end_date >= today - timedelta(weeks=WEEKS)][:1]
    out = [c for c in (_course_chart(user, card, now) for card in ready) if c]
    return out or [_calendar_chart(user, now)]
