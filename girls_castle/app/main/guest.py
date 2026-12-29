"""Visiting the castle as a guest, without an account (Abeer 2026-12-27).

/guest opens the guest tour: a sample of what members see (made-up data, labelled as a sample), a small exercise to try,
and what an account and a membership add. It switches on "guest mode" in the session: a slim bar with a sign-up link
follows her on the public pages, and a members-only page answers with a door page (what is inside, how to open it)
instead of the bare sign-in form. Nothing is stored about a guest, and guest mode gives no access of any kind.

Not to be confused with User.access() == "guest", which is a member whose free trial has ended.
"""
from flask import redirect, render_template, request, session, url_for
from flask_login import current_user

# A members-only path -> the door page text (gt.door.<key>)
DOORS = (("/practice", "practice"), ("/coach", "coach"), ("/courses", "courses"), ("/programs", "courses"),
         ("/placement", "placement"), ("/learning", "learning"), ("/my-castle/members", "members"),
         ("/book-club", "book"), ("/events", "events"), ("/community", "community"), ("/my-castle", "castle"))


def guest_mode():
    """True while a visitor without an account is touring the castle. Signing in ends the visit."""
    if current_user.is_authenticated:
        session.pop("guest", None)
        return False
    return bool(session.get("guest"))


def door_key(path):
    return next((key for prefix, key in DOORS if path == prefix or path.startswith(prefix + "/")), "other")


def register(bp):
    @bp.route("/guest")
    def guest_tour():
        from flask import current_app
        from ..founding import is_open
        from ..free_month import rule_words, settings as free_settings
        from ..plans import COURSE_FEATURES, FREE_FEATURES, paid_plans_open
        from .live_now import castle_now
        from .routes import PLANS, PLAN_FEATURES
        if not current_user.is_authenticated:
            session["guest"] = True
        plans_open = paid_plans_open()        # the same offers as the membership page, so the two never disagree
        return render_template("guest/tour.html", now_info=castle_now(None), plans_open=plans_open,
                               founding_open=is_open() and plans_open, features=PLAN_FEATURES,
                               best=min(PLANS, key=lambda p: p["per_month"]), free_features=FREE_FEATURES,
                               free_rule=rule_words(free_settings()), course_features=COURSE_FEATURES,
                               course_founding=current_app.config["FOUNDING_DAYS"])

    @bp.route("/guest/door")
    def guest_door():
        from ..auth.routes import _safe_next
        from ..towers import leads_to_closed_tower
        target = _safe_next(request.args.get("next")) or url_for("member.dashboard")
        if current_user.is_authenticated:
            return redirect(target)
        return render_template("guest/door.html", target=target, key=door_key(target),
                               closed=leads_to_closed_tower(target))

    @bp.route("/guest/leave", methods=["POST"])
    def guest_leave():
        session.pop("guest", None)
        return redirect(url_for("main.home"))
