"""Admin: the free month (app/free_month.py). What a committed member does, until when new accounts get the month, the
automatic renewal, and how far every member with a free month has come."""
from datetime import datetime

from flask import render_template, request, redirect, url_for, flash, abort

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..free_month import NUMBERS, overview, save_settings, settings
from ..i18n import translate as t
from ..models import SUPER_ADMIN, ADMIN
from .routes import bp, _confirm


@bp.route("/free-month", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def free_month():
    if request.method == "POST":
        _confirm()
        raw = (request.form.get("until") or "").strip()
        try:
            until = datetime.strptime(raw, "%Y-%m-%d").date() if raw else None
            events, rooms = int(request.form["events"]), int(request.form["rooms"])
        except (KeyError, ValueError):
            abort(400)
        save_settings(events, rooms, until, request.form.get("renew") == "1")
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.free_month"))
    return render_template("admin/free_month.html", rule=settings(), limits=NUMBERS, rows=overview(), confirm=ConfirmForm())
