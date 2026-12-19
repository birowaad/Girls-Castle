"""Members: the "help us improve the platform" survey. Suggestions go to the admin page and to GitHub (app/suggestions.py)."""
from datetime import timedelta

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Suggestion, SUGGESTION_AREAS, SUGGESTION_CATEGORIES, User, Role
from ..models.base import utcnow
from ..services import notify
from .. import suggestions as gh
from .routes import bp

TITLE_MIN, TITLE_MAX, BODY_MIN, BODY_MAX = 5, 120, 20, 2000


@bp.route("/suggest", methods=["GET", "POST"])
@login_required
@limiter.limit("6 per hour", methods=["POST"])
def suggest():
    mine = (Suggestion.query.filter_by(user_id=current_user.id).order_by(Suggestion.created_at.desc()).limit(20).all())
    form = {}
    if request.method == "POST":
        if not ConfirmForm().validate_on_submit():
            abort(400)
        f = request.form
        if f.get("website"):                          # hidden field only bots fill in
            return redirect(url_for("member.suggest"))
        form = {"category": f.get("category"), "area": f.get("area"), "title": (f.get("title") or "").strip(),
                "body": (f.get("body") or "").strip(), "importance": f.get("importance", type=int)}
        error = None
        since = utcnow() - timedelta(days=1)
        today = Suggestion.query.filter(Suggestion.user_id == current_user.id, Suggestion.created_at >= since)
        if form["category"] not in SUGGESTION_CATEGORIES or form["area"] not in SUGGESTION_AREAS:
            error = t("sug.err_choose")
        elif not TITLE_MIN <= len(form["title"]) <= TITLE_MAX or not BODY_MIN <= len(form["body"]) <= BODY_MAX:
            error = t("sug.err_length", min=BODY_MIN)
        elif today.count() >= current_app.config.get("SUGGESTIONS_PER_DAY", 3):
            error = t("sug.err_daily")
        elif today.filter(Suggestion.title == form["title"]).first():
            error = t("sug.err_duplicate")
        if error:
            flash(error, "error")
            return render_template("member/suggest.html", mine=mine, form=form, categories=SUGGESTION_CATEGORIES,
                                   areas=SUGGESTION_AREAS, confirm=ConfirmForm()), 400
        s = Suggestion(user_id=current_user.id, category=form["category"], area=form["area"], title=form["title"],
                       body=form["body"], importance=form["importance"] if form["importance"] in (1, 2, 3) else None)
        db.session.add(s)
        db.session.flush()
        for staff in User.query.join(Role).filter(Role.name.in_(("super_admin", "admin"))):
            notify(staff.id, "notif.suggestion", url_for("admin.suggestions"), name=current_user.full_name,
                   name_ar=current_user.full_name)
        db.session.commit()
        gh.send(s)                                     # never raises; an error is kept for the admin to retry
        db.session.commit()
        flash(t("sug.thanks", ref=s.ref), "success")
        return redirect(url_for("member.suggest"))
    return render_template("member/suggest.html", mine=mine, form=form, categories=SUGGESTION_CATEGORIES,
                           areas=SUGGESTION_AREAS, confirm=ConfirmForm())
