"""Which Speaking Course fits the level the test found. One rule for the public link and for the members' result page."""
from flask_login import current_user

from ..plans import course_cards

CEFR_COURSE = {"A1": 1, "A2": 1, "B1": 2, "B2": 2}      # C1 is above both courses: practice rooms and events instead
LEVEL_COURSE = {"A1-A2": 1, "B1-B2": 2}                 # no exact level (a trainer chose the course level)


def course_for(cefr, level):
    """{"card": one of plans.course_cards() or None when she is above both courses}, or None when she already has a
    seat in that course (nothing to offer)."""
    n = CEFR_COURSE.get(cefr) if cefr else LEVEL_COURSE.get(level)
    card = next((c for c in course_cards() if c["n"] == n), None)
    if card and card["program"] and current_user.is_authenticated:
        from ..models import Batch, Enrollment
        if (Enrollment.query.join(Batch).filter(Enrollment.user_id == current_user.id, Batch.program_id == card["program"].id,
                                                Enrollment.status.in_(("pending", "active"))).first()):
            return None
    return {"card": card}
