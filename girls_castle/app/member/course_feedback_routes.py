"""The end-of-course survey and the testimonial a student may offer after it (app/feedback/).

Open to every signed-in student with a confirmed seat, also after her membership ended: she paid for the course.
The two are separate steps: the survey is sent without any consent, and nothing of it reaches the testimonial."""
from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Batch, CourseReview, REVIEW_NAMES, REVIEW_PLACES
from ..feedback import reviews, service
from ..feedback.questions import FORMS, SECTION_OF, check, read
from .routes import bp


def _confirm():
    if not ConfirmForm().validate_on_submit():
        abort(400)


def _batch(batch_id):
    """Her batch and where she stands with its survey. Someone else's batch does not exist for her."""
    batch = db.get_or_404(Batch, batch_id)
    state = service.state(current_user, batch)
    if state is None:
        abort(404)
    return batch, state


@bp.route("/course-feedback/<int:batch_id>", methods=["GET", "POST"])
@login_required
@limiter.limit("20 per hour", methods=["POST"])
def course_feedback(batch_id):
    batch, state = _batch(batch_id)
    if request.method == "POST":
        _confirm()
    if state == "early":
        return render_template("member/course_feedback_closed.html", batch=batch), 403
    return _survey(batch, state, "end")


@bp.route("/platform-survey/<int:batch_id>", methods=["GET", "POST"])
@login_required
@limiter.limit("20 per hour", methods=["POST"])
def week_survey(batch_id):
    """The short survey about the platform, while the course is running (only when an admin opened it for her batch)."""
    if request.method == "POST":
        _confirm()
    return _survey(*_week(batch_id), "week")


def _week(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    state = service.week_state(current_user, batch)
    if state is None:
        abort(404)
    return batch, state


def _survey(batch, state, form):
    sections, _, numbers = FORMS[form]
    thanks = url_for("member.course_feedback_thanks", batch_id=batch.id, form=None if form == "end" else form)
    if state == "sent":
        if request.method == "POST":
            flash(t("cfb.already"), "info")
        return redirect(thanks)
    errors = {}
    if request.method == "POST":
        data = read(request.form, form)
        errors = check(data, form)
        if not errors:
            if service.submit(current_user, batch, data, form) is None:
                flash(t("cfb.already"), "info")
            return redirect(thanks)
        service.save_draft(current_user, batch, data, form)
        flash(t("cfb.fix_errors", n=len(errors)), "error")
    else:
        data = service.draft_data(service.draft_of(current_user, batch, form=form))
    return render_template("member/course_feedback.html", batch=batch, data=data, errors=errors, sections=sections, numbers=numbers,
                           week=form == "week", first_error=next((name for name, _ in sections if any(SECTION_OF[k] == name for k in errors)), None),
                           confirm=ConfirmForm()), 400 if errors else 200


@bp.route("/course-feedback/<int:batch_id>/draft", methods=["POST"])
@login_required
@limiter.limit("300 per hour")
def course_feedback_draft(batch_id):
    """Keeps her answers while she moves through the form (static/js/course-feedback.js)."""
    _confirm()
    batch, state = _batch(batch_id)
    if state != "open" or not service.save_draft(current_user, batch, read(request.form)):
        return jsonify({"ok": False, "error": t("cfb.already")}), 409
    return jsonify({"ok": True})


@bp.route("/platform-survey/<int:batch_id>/draft", methods=["POST"])
@login_required
@limiter.limit("300 per hour")
def week_survey_draft(batch_id):
    _confirm()
    batch, state = _week(batch_id)
    if state != "open" or not service.save_draft(current_user, batch, read(request.form, "week"), "week"):
        return jsonify({"ok": False, "error": t("cfb.already")}), 409
    return jsonify({"ok": True})


@bp.route("/course-feedback/<int:batch_id>/thanks")
@login_required
def course_feedback_thanks(batch_id):
    """Received. Then the separate invitation to share her experience; "no" is already chosen."""
    batch, _ = _batch(batch_id)
    if not _sent_any(batch):
        return redirect(url_for("member.course_feedback", batch_id=batch.id))
    if request.args.get("share") == "yes":
        return redirect(url_for("member.course_review", batch_id=batch.id))
    if request.args.get("share") == "no":
        return redirect(url_for("member.dashboard"))
    mine = CourseReview.query.filter_by(user_id=current_user.id, batch_id=batch.id).first()
    return render_template("member/course_feedback_thanks.html", batch=batch, mine=mine)


def _sent_any(batch):
    return bool(service.sent(current_user.id, batch.id) or service.sent(current_user.id, batch.id, "week"))


@bp.route("/course-review/<int:batch_id>", methods=["GET", "POST"])
@login_required
@limiter.limit("10 per hour", methods=["POST"])
def course_review(batch_id):
    batch, _ = _batch(batch_id)
    if not _sent_any(batch):        # only a student who sent a survey of this batch
        flash(t("crv.survey_first"), "info")
        return redirect(url_for("member.course_feedback", batch_id=batch.id))
    mine = CourseReview.query.filter_by(user_id=current_user.id, batch_id=batch.id).first()
    values, errors = mine, {}
    if request.method == "POST":
        _confirm()
        values, errors = reviews.read(request.form, current_user)
        if not errors:
            reviews.send(current_user, batch, values)
            db.session.commit()
            flash(t("crv.sent"), "success")
            return redirect(url_for("member.course_review", batch_id=batch.id))
        flash(t("cfb.fix_errors", n=len(errors)), "error")
    photo = current_user.profile.avatar_photo if current_user.profile else None
    return render_template("member/course_review.html", batch=batch, mine=mine, v=values, errors=errors, photo=photo,
                           names=REVIEW_NAMES, places=REVIEW_PLACES, body_max=reviews.BODY_MAX,
                           editing=bool(errors) or mine is None or request.args.get("edit") == "1",
                           confirm=ConfirmForm()), 400 if errors else 200


@bp.route("/course-review/<int:batch_id>/withdraw", methods=["POST"])
@login_required
def course_review_withdraw(batch_id):
    _confirm()
    mine = CourseReview.query.filter_by(user_id=current_user.id, batch_id=batch_id).first_or_404()
    if mine.consent_withdrawn_at is None:
        reviews.withdraw(mine, current_user.id)
        db.session.commit()
    flash(t("crv.withdrawn"), "success")
    return redirect(url_for("member.course_review", batch_id=batch_id))
