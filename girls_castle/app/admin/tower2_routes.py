"""Admin: Tower 2 (Way to Speak) free courses, their weekly 25-minute group sessions and the distinguished members.

/admin/tower2
  - the free courses (Program.tower == 2) with links to the course builder; one click creates Miss.Ibtihal's
    Phonetics and Shadowing courses when they are missing;
  - each course's weekly session slots (event templates, edited on the event templates page) and a button that
    creates the slots with the defaults and makes the next 7 days of sessions;
  - members ranked by their Tower 2 work this month or last month (weeks active, lessons, sessions, challenges),
    to help the team pick the distinguished members for the 20% discount (issued at /admin/contest).
"""
from datetime import timedelta

from flask import render_template, request, redirect, url_for, flash
from flask_login import current_user

from .. import tower2_courses as t2c
from ..decorators import role_required
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import SUPER_ADMIN, ADMIN, TRAINER
from .routes import bp, _confirm


@bp.route("/tower2")
@role_required(SUPER_ADMIN, ADMIN, TRAINER)
def tower2():
    from ..tower2 import period_bounds
    offset = 1 if request.args.get("month") == "last" else 0
    start, end = period_bounds("month", offset=offset)
    courses = [{"program": p, "slots": t2c.schedule(p), "lessons": sum(len(m.lessons) for m in p.modules),
                "upcoming": t2c.upcoming_sessions(p, limit=3)} for p in t2c.free_courses(published_only=False)]
    missing = [slug for slug in t2c.STARTERS if not any(c["program"].slug == slug for c in courses)]
    return render_template("admin/tower2.html", courses=courses, missing=missing, offset=offset, start=start,
                           end=end - timedelta(seconds=1), rows=t2c.candidates(start, end), confirm=ConfirmForm(),
                           minutes=t2c.SESSION_MINUTES)


@bp.route("/tower2/setup", methods=["POST"])
@role_required(SUPER_ADMIN, ADMIN)
def tower2_setup():
    """Create what is missing: the two starter courses, their weekly slots, then the next 7 days of sessions."""
    _confirm()
    what = request.form.get("what")
    if what == "courses":
        n = t2c.ensure_starter_courses()
        flash(t("t2c.admin_made_courses", n=n), "success")
    elif what == "schedule":
        n = t2c.ensure_schedule(current_user.id)
        from ..events.generate import generate
        made = generate(7)
        flash(t("t2c.admin_made_schedule", n=n, e=made), "success")
    return redirect(url_for("admin.tower2"))
