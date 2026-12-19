"""Her profile card inside each tower of the castle.

Every tower shows the same card, built the same way: her name, title, level and her achievement hours and
minutes, counted by journey.practice_time() (live lessons, ended events, real voice-room time and finished
challenges). Under it, each tower adds its own part:

- Tower 1 (Speaking Courses, paid): her seats and whether the payment is confirmed (only then the course opens).
- Tower 2 (Way to Speak, free): the weekly / monthly challenges she finished, with the minutes each one added.
- Tower 3 (Community): events and Book Club discussions she joined, her posts and comments.
- Tower 4 (Growth): her badges.

Any member can enter any tower; only Tower 1's course content waits for a confirmed payment.
"""
from .models.base import utcnow

TOWERS = (1, 2, 3, 4)


def tower_profile(user, num):
    """Everything the profile card needs, or None for a visitor who is not signed in."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    from .journey import practice_time, contribution, rank_for, shows_rank, week_start, month_start
    stats = contribution(user)
    card = {"tower": num, "user": user, "time": practice_time(user), "minutes": stats["minutes"],
            "rank": rank_for(stats) if shows_rank(user) else None,
            "level": user.profile.english_level if user.profile else None}
    from .points import balance
    card["points"] = balance(user, stats)
    if num in (1, 2):      # the English towers: her placement test, free the first time and once a month
        card["placement"] = _placement(user, card["points"]["balance"])
    if num == 1:
        card["seats"] = _seats(user)
    elif num == 2:
        card["challenges"] = _challenges(user, week_start(), month_start())
        from .tower2 import achievement
        card["t2"] = achievement(user)      # her achievement level as a self-learner (share of open challenges done)
    elif num == 3:
        card["community"] = {"events": stats["events"], "sessions": stats["sessions"], "talk": stats["talk"]}
    elif num == 4:
        from .journey import badge_progress, next_badge
        badges = badge_progress(user, stats)
        card["badges"] = {"earned": [b for b in badges if b["earned"]], "total": len(badges), "next": next_badge(badges)}
    return card


def _seats(user):
    from .courses.routes import course_progress
    out = []
    for e in user.enrollments:
        if e.status == "withdrawn":
            continue
        p = e.batch.program
        out.append({"e": e, "program": p, "batch": e.batch, "paid": e.paid,
                    "progress": course_progress(user.id, p) if e.paid and p.modules else None})
    out.sort(key=lambda x: (not x["paid"], x["batch"].start_date), reverse=False)
    return out


def _challenges(user, ws, ms):
    from .journey import finished_challenges
    from .models import ChallengeEntry
    done = finished_challenges(user.id)
    rows = [{"c": e.challenge, "e": e, "minutes": e.challenge.practice_minutes(), "when": e.done_at} for e in done]
    open_n = ChallengeEntry.query.filter_by(user_id=user.id, status="joined").count()
    return {"rows": rows, "n": len(rows), "minutes": sum(r["minutes"] for r in rows),
            "weekly": sum(1 for r in rows if r["c"].period == "weekly"),
            "monthly": sum(1 for r in rows if r["c"].period == "monthly"),
            "week_minutes": sum(r["minutes"] for r in rows if r["when"] >= ws),
            "month_minutes": sum(r["minutes"] for r in rows if r["when"] >= ms),
            "open": open_n, "now": utcnow()}


def _placement(user, have):
    """Her placement test in Towers 1 and 2: {last, level, free_from, paid, cost, balance, enough}.
    free_from is None when she can take it now for free (first time, or 30 days since her last test)."""
    from datetime import timedelta
    from flask import current_app
    from .placement.routes import RETAKE_DAYS, paid_retake, early_retake
    from .models import PlacementAttempt
    from .points import setting
    last = (PlacementAttempt.query.filter_by(user_id=user.id)
            .order_by(PlacementAttempt.created_at.desc()).first())
    free_from = None
    if last is not None and not user.has_role("super_admin", "admin", "trainer"):
        when = last.created_at + timedelta(days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS)))
        if when > utcnow() and not early_retake(user, last)["ok"]:
            free_from = when
    cost = setting("placement_retake_points")
    return {"last": last, "level": user.profile.english_level if user.profile else None, "free_from": free_from,
            "paid": bool(free_from and paid_retake(user.id, last)), "cost": cost, "balance": have, "enough": have >= cost}
