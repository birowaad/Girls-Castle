"""Admin: which towers are open (app/towers.py open_towers). A closed tower's card says "مغلق" and has no link."""
from flask import flash, redirect, render_template, request, url_for

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import SUPER_ADMIN, ADMIN
from ..towers import TOWERS, open_towers, save_open_towers
from .routes import bp, _confirm


@bp.route("/towers", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def open_towers_page():
    if request.method == "POST":
        _confirm()
        save_open_towers(int(n) for n in request.form.getlist("open") if n.isdigit())
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.open_towers_page"))
    return render_template("admin/open_towers.html", towers=TOWERS, open=open_towers(), confirm=ConfirmForm())
