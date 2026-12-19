"""Admin: castle points settings. How many points a placement-test retake costs (before the month is up), and how
many points a completed lesson, course task and challenge add. Values live in site_settings (app/points.py)."""
from flask import render_template, request, redirect, url_for, flash

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import PointSpend, User, SUPER_ADMIN, ADMIN
from ..points import SETTINGS, setting, save_settings
from .routes import bp, _confirm


@bp.route("/points", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def points():
    if request.method == "POST":
        _confirm()
        values = {}
        for key in SETTINGS:
            raw = (request.form.get(key) or "").strip()
            if raw.isdigit():
                values[key] = int(raw)
        save_settings(values)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.points"))
    spends = (db.session.query(PointSpend, User).join(User, User.id == PointSpend.user_id)
              .order_by(PointSpend.created_at.desc()).limit(50).all())
    return render_template("admin/points.html", settings=[(k, setting(k), SETTINGS[k]) for k in SETTINGS],
                           spends=spends, confirm=ConfirmForm())
