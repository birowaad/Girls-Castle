"""Admin: questions members sent to the team because Dalila did not know the answer (app/companion/support.py)."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..companion import support as desk
from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import ADMIN, SUPER_ADMIN, SUPPORT_STATUSES, SupportQuestion
from .routes import bp, _confirm


@bp.route("/support", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def support():
    status = request.args.get("status") if request.args.get("status") in (*SUPPORT_STATUSES, "taught") else "open"
    if request.method == "POST":
        _confirm()
        q = db.get_or_404(SupportQuestion, request.form.get("question_id", type=int))
        action = request.form.get("action")
        back = redirect(url_for("admin.support", status=status))
        if action == "answer":
            text = (request.form.get("answer") or "").strip()[:3000]
            general = " ".join((request.form.get("general") or "").split())[:200] if request.form.get("teach") else None
            if not text or (request.form.get("teach") and not general):
                flash(t("support.need_answer" if not text else "support.need_general"), "error")
                return back
            told = desk.reply(q, text, current_user, general)
            flash(t("support.answer_sent" if told else "flash.saved", name=q.user.first_name), "success")
        elif action in ("close", "reopen"):
            q.status = "closed" if action == "close" else "answered" if q.answer else "open"
            db.session.commit()
            flash(t("flash.saved"), "success")
        else:
            abort(400)
        return back
    query = SupportQuestion.query
    query = query.filter(SupportQuestion.taught.is_(True)) if status == "taught" else query.filter_by(status=status)
    # the longest-waiting question first while it is open, the newest first afterwards
    order = SupportQuestion.id.asc() if status == "open" else SupportQuestion.id.desc()
    counts = {s: SupportQuestion.query.filter_by(status=s).count() for s in SUPPORT_STATUSES}
    counts["taught"] = SupportQuestion.query.filter(SupportQuestion.taught.is_(True)).count()
    return render_template("admin/support.html", items=query.order_by(order).limit(200).all(), status=status, counts=counts)
