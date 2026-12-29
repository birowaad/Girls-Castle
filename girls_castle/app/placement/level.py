"""What the member's home page says about her speaking placement test: the invitation in the course card, or her level."""
from ..models import PlacementAttempt


def level_card(user):
    """{taken, attempt_id, level}. level is None while her answers are being heard or wait for the trainer. Once a
    trainer has confirmed it, her account's level is the one shown: the team may have changed it since."""
    last = PlacementAttempt.query.filter_by(user_id=user.id).order_by(PlacementAttempt.created_at.desc()).first()
    if last is None:
        return {"taken": False, "attempt_id": None, "level": None}
    level = None
    if last.status == "confirmed":
        level = (user.profile.english_level if user.profile else None) or last.confirmed_level
    elif last.level_known:
        level = last.suggested_level
    return {"taken": True, "attempt_id": last.id, "level": level}
