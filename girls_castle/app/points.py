"""Spending castle points, and the point values the admin can change.

- Earned points are computed in journey.points() from what she did; the values for a lesson, a task and a
  challenge come from here so the admin can change them (Admin > Members > Castle points).
- Her balance = earned - spent. Her title (rank) is based on what she earned, so spending never lowers it.
- Points buy a placement-test retake before the 30 days are up (placement/routes.py) and a missed day of her streak
  (app/streak.py).
"""
from flask import g, has_app_context
from sqlalchemy import func

from .extensions import db

# key -> (default, smallest, largest). Values are whole points.
SETTINGS = {
    "placement_retake_points": (20, 0, 1000),   # an early placement-test retake (instead of a fee)
    "points_lesson": (2, 0, 50),                # a course lesson (video / reading) completed
    "points_task": (3, 0, 50),                  # a course task: she sent in her work
    "points_task_late": (1, 0, 50),             # a course task sent after its due date (weekly plan)
    "points_challenge": (3, 0, 50),             # a weekly / monthly learning-center challenge finished
    "streak_restore_points": (10, 0, 1000),     # winning back one missed day of her streak
}


def setting(key):
    """The admin's value for a points setting, or its default."""
    default, lo, hi = SETTINGS[key]
    if not has_app_context():
        return default
    cache = g.setdefault("_points_settings", None)
    if cache is None:
        from .models import SiteSetting
        try:
            cache = {s.key: s.value for s in SiteSetting.query.filter(SiteSetting.key.in_(list(SETTINGS)))}
        except Exception:      # table not created yet (before the migration runs)
            db.session.rollback()
            cache = {}
        g._points_settings = cache
    try:
        return max(lo, min(hi, int(cache.get(key, default))))
    except (TypeError, ValueError):
        return default


def save_settings(values):
    """values: {key: int}. Unknown keys are ignored; numbers are kept inside their allowed range."""
    from .models import SiteSetting
    for key, raw in values.items():
        if key not in SETTINGS:
            continue
        default, lo, hi = SETTINGS[key]
        v = max(lo, min(hi, int(raw)))
        row = db.session.get(SiteSetting, key)
        if row is None:
            db.session.add(SiteSetting(key=key, value=str(v)))
        else:
            row.value = str(v)
    g.pop("_points_settings", None)


def spent(user_id):
    from .models import PointSpend
    return int(db.session.query(func.coalesce(func.sum(PointSpend.points), 0))
               .filter(PointSpend.user_id == user_id).scalar() or 0)


def balance(user, stats=None):
    """{earned, spent, balance} for her. Balance never shows below zero (e.g. after the admin lowers a value)."""
    from .journey import contribution, points
    stats = stats or contribution(user)
    earned = points(stats)
    out = spent(user.id)
    return {"earned": earned, "spent": out, "balance": max(0, earned - out)}


def spend(user, amount, reason):
    """Take `amount` points from her balance. Returns the new balance, or None if she does not have enough.
    The caller commits."""
    from .models import PointSpend
    amount = max(0, int(amount))      # 0 = the admin made it free: still recorded, so the retake opens
    b = balance(user)
    if b["balance"] < amount:
        return None
    db.session.add(PointSpend(user_id=user.id, points=amount, reason=reason))
    return b["balance"] - amount
