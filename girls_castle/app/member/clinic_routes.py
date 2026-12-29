"""Tower 1 clinic, student side: flag a grammar or pronunciation problem and follow it (app/clinic.py)."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import SkillRequest, SKILL_REQUEST_SKILLS
from .. import clinic as svc
from .routes import bp


@bp.route("/clinic", methods=["GET", "POST"])
@login_required
@limiter.limit("10 per hour", methods=["POST"])
def clinic():
    batches = svc.paid_batches(current_user)
    can_ask = svc.can_ask(current_user, batches)
    svc.close_finished()
    form = {}
    if request.method == "POST":
        if not ConfirmForm().validate_on_submit():
            abort(400)
        if not can_ask:
            abort(403)
        batch = next((b for b in batches if b.id == request.form.get("batch", type=int)),
                     batches[0] if batches else None)        # no batch: a member in her free month
        form = {"skill": request.form.get("skill"), "body": request.form.get("body", "")}
        _, err = svc.submit(current_user, form["skill"], form["body"], batch)
        if not err:
            flash(t("clinic.sent"), "success")
            return redirect(url_for("member.clinic"))
        flash(t(err, n=svc.OPEN_LIMIT, min=svc.BODY_MIN, max=svc.BODY_MAX), "error")
    mine = (SkillRequest.query.filter_by(user_id=current_user.id).order_by(SkillRequest.created_at.desc())
            .limit(20).all())
    return render_template("member/clinic.html", batches=batches, can_ask=can_ask, mine=mine, form=form,
                           skills=SKILL_REQUEST_SKILLS,
                           upcoming=svc.upcoming_clinics([b.id for b in batches], user=current_user),
                           body_max=svc.BODY_MAX)

