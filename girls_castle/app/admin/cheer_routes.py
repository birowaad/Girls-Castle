"""The trainer reacts to a finished task (app/cheers.py). One address for all the pages that show the buttons."""
from flask import abort, flash, jsonify, redirect, request, url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from .. import cheers
from ..decorators import role_required
from ..extensions import db, limiter
from ..i18n import translate as t
from ..models import CHEER_KINDS, ChallengeEntry, LessonProgress
from .routes import ALL_STAFF, _confirm, _wants_json, bp


@bp.route("/cheer/<any(task, challenge):what>/<int:target_id>", methods=["POST"])
@role_required(*ALL_STAFF)
@limiter.limit("120 per minute", key_func=lambda: f"cheer:{current_user.get_id()}")
def cheer(what, target_id):
    """kind=<reaction> sets it, kind=off takes it back, kind=note saves the comment. Sending the same thing twice
    (a slow connection) changes nothing."""
    _confirm()
    kind = request.form.get("kind", "")
    if kind not in CHEER_KINDS and kind not in ("off", "note"):
        abort(400)
    model = LessonProgress if what == "task" else ChallengeEntry
    if not cheers.may_cheer(db.get_or_404(model, target_id)):
        abort(403)
    for attempt in range(2):
        target = db.get_or_404(model, target_id)
        if not cheers.finished(target):       # she deleted her recording while this page was open
            if _wants_json():
                return jsonify({"ok": False, "error": t("cheer.gone")}), 409
            flash(t("cheer.gone"), "info")
            break
        if kind == "note":
            row = cheers.save(target, note=" ".join((request.form.get("note") or "").split()))
        else:
            row = cheers.save(target, kind="" if kind == "off" else kind)
        try:
            db.session.commit()
        except IntegrityError:                # the same button pressed twice at the same moment
            db.session.rollback()
            if attempt:
                raise
            continue
        if _wants_json():
            return jsonify({"ok": True, "kind": row.kind if row else None, "note": row.note if row else None,
                            "message": t("cheer.saved")})
        flash(t("cheer.saved"), "success")
        break
    back = request.form.get("next") or ""
    return redirect(back if back.startswith("/") and back[1:2] not in ("/", "\\") else
                    url_for("admin.member_detail", user_id=target.user_id))
