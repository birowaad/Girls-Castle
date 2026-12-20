"""Admin: members' improvement suggestions, with approve / reject / done, mirrored on GitHub issues."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import Suggestion, SUGGESTION_STATUSES, SUGGESTION_CATEGORIES, SUPER_ADMIN, ADMIN
from ..models.base import utcnow
from ..services import notify
from .. import suggestions as gh
from .routes import bp, _confirm


def _decide(s, status, note=None, by=None):
    s.status = status
    if note is not None:
        s.admin_note = note.strip()[:1000] or None
    s.reviewed_by_id, s.reviewed_at = (by.id if by else s.reviewed_by_id), utcnow()
    title = s.title[:60].replace("|", " ").replace("=", " ")   # notification params are stored as "k=v|k=v"
    notify(s.user_id, f"notif.suggestion_{status}", url_for("member.suggest"), title=title)


@bp.route("/suggestions", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def suggestions():
    status = request.args.get("status") if request.args.get("status") in SUGGESTION_STATUSES else None
    if request.method == "POST":
        _confirm()
        action = request.form.get("action")
        if action == "pull":                          # the dev team may have approved / closed issues on GitHub
            changed = 0
            for s in Suggestion.query.filter(Suggestion.issue_number.isnot(None),
                                             Suggestion.status.in_(("pending", "approved"))):
                new = gh.pull(s)
                if new:
                    _decide(s, new)
                    changed += 1
            db.session.commit()
            flash(t("sug.pulled", n=changed), "success")
            return redirect(url_for("admin.suggestions", status=status))
        s = db.get_or_404(Suggestion, request.form.get("suggestion_id", type=int))
        if action == "retry":
            ok = gh.push_status(s) if s.issue_number else gh.send(s)
        else:
            if action not in SUGGESTION_STATUSES:
                abort(400)
            _decide(s, action, request.form.get("note"), current_user)
            db.session.commit()
            ok = gh.push_status(s)
        db.session.commit()
        flash(t("flash.saved") if ok or not gh.enabled() else t("sug.github_failed"), "success" if ok or not gh.enabled() else "error")
        return redirect(url_for("admin.suggestions", status=status) + f"#s{s.id}")
    q = Suggestion.query
    if status:
        q = q.filter_by(status=status)
    counts = {st: Suggestion.query.filter_by(status=st).count() for st in SUGGESTION_STATUSES}
    return render_template("admin/suggestions.html", items=q.order_by(Suggestion.created_at.desc()).limit(200).all(),
                           status=status, statuses=SUGGESTION_STATUSES, counts=counts, categories=SUGGESTION_CATEGORIES,
                           github=gh.enabled())
