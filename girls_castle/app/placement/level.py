"""What the member's home page says about her speaking placement test: the line in the course card, and her level."""
import json

from ..models import PlacementAttempt


def level_card(user):
    """{taken, attempt_id, level, wait_until}. wait_until: when she may take it again (None = now; the test page has the
    details and the early ways). level is None while her answers are being heard or gave no level. Once the
    team has confirmed it, her account's level is the one shown: the team may have changed it since."""
    last = PlacementAttempt.query.filter_by(user_id=user.id).order_by(PlacementAttempt.created_at.desc()).first()
    if last is None:
        return {"taken": False, "attempt_id": None, "level": None, "wait_until": None}
    from .routes import _next_allowed
    level = None
    if last.status == "confirmed":
        level = (user.profile.english_level if user.profile else None) or last.confirmed_level
    elif last.level_known:
        level = last.suggested_level
    return {"taken": True, "attempt_id": last.id, "level": level, "wait_until": _next_allowed(last)}


def cefr_of(a):
    """The exact CEFR level of a test, while it agrees with the course level (the team may have chosen another), or
    None: an old test, or nothing was heard."""
    from .scoring import cefr_for, level_for
    d = json.loads(a.details or "{}")
    score = a.final_score if a.final_score is not None else a.total
    judged = a.final_score is not None or d.get("speech_recognised")
    # Until the team decides, she keeps the level she was told that day, also after the borders have moved.
    cefr = a.final_score is None and d.get("cefr") or cefr_for(score)
    return cefr if d.get("v") == 2 and judged and level_for(score) == (a.confirmed_level or a.suggested_level) else None
