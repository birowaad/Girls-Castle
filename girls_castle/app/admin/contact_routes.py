"""Admin: the subscription contact link (where 'Subscribe via Telegram' and payment questions go). app/contact.py"""
from flask import current_app, flash, redirect, render_template, request, url_for

from ..contact import handle, saved_value, save, trainer_contact_url
from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import SUPER_ADMIN, ADMIN
from ..plans import paid_plans_open, save_paid_plans_open
from .routes import bp, _confirm


@bp.route("/contact", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def contact():
    if request.method == "POST":
        _confirm()
        if not save(request.form.get("trainer_contact_url")):
            flash(t("contact.invalid"), "error")
            return redirect(url_for("admin.contact"))
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.contact"))
    url = trainer_contact_url()
    return render_template("admin/contact.html", url=url, handle=handle(url), saved=saved_value(),
                           default=current_app.config.get("TRAINER_CONTACT_URL"), confirm=ConfirmForm(),
                           plans_open=paid_plans_open())


@bp.route("/contact/plans", methods=["POST"])
@role_required(SUPER_ADMIN, ADMIN)
def paid_plans():
    """Show or hide the founding card and the paid plans on the membership page (app/plans.py)."""
    _confirm()
    save_paid_plans_open(request.form.get("open") == "1")
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.contact") + "#plans")
