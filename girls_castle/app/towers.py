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
    if num == 1:
        card["seats"] = _seats(user)
    elif num == 2:
        card["challenges"] = _challenges(user, week_start(), month_start())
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
