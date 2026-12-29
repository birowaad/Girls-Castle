"""What the membership page offers.

Abeer, 2026-12-28: for now the page shows one free membership (a month, for committed members, renewed by the team for
the next month when she kept her commitment) and the paid Speaking Course, levels 1 and 2. The other plans (founding
card and the 1 / 3 / 6 month prices) are closed, not deleted: the switch at Admin > Members > Subscription contact
brings them back.

The free month is given by hand: Admin > Members > plan "Free" > 1 month > Activate. Activating again adds a month.
"""
from .extensions import db

SETTING_KEY = "paid_plans_open"
FREE_FEATURES = ("placement", "coach", "rooms", "events")
COURSE_FEATURES = ("shadowing", "daily", "partner", "live", "follow", "points", "founding", "certificate", "plan")
COURSE_LEVELS = ((1, "A1-A2"), (2, "B1-B2"))


def paid_plans_open():
    """True when the founding card and the paid plans are shown. Closed until the admin opens them."""
    from flask import g
    if "_paid_plans_open" not in g:
        from .models import SiteSetting
        try:
            row = db.session.get(SiteSetting, SETTING_KEY)
        except Exception:      # table not created yet
            db.session.rollback()
            row = None
        g._paid_plans_open = bool(row and row.value == "1")
    return g._paid_plans_open


def save_paid_plans_open(on):
    from flask import g
    from .models import SiteSetting
    row = db.session.get(SiteSetting, SETTING_KEY)
    if row is None:
        db.session.add(SiteSetting(key=SETTING_KEY, value="1" if on else "0"))
    else:
        row.value = "1" if on else "0"
    g.pop("_paid_plans_open", None)


def course_cards():
    """The Speaking Course cards, one per level: [{n, level, program, batch}]. `program` is the published paid course
    whose first listed level is this one (a beginners' course that also welcomes intermediates is level 1), one with a
    free seat first; `batch` is its next batch with a free seat. Both may be None."""
    from .models import Program
    programs = (Program.query.filter_by(is_published=True).filter(Program.tower == 1)
                .order_by(Program.sort_order, Program.id).all())
    cards = []
    for n, level in COURSE_LEVELS:
        found = [(p, next((b for b in p.open_batches() if not b.is_full()), None))
                 for p in programs if p.level_list()[:1] == [level]]
        program, batch = next((f for f in found if f[1]), found[0] if found else (None, None))
        cards.append({"n": n, "level": level, "program": program, "batch": batch})
    return cards
