from flask import Blueprint, render_template, request
from flask_login import login_required, current_user

from ..decorators import member_access_required

from ..models import LearningResource, RESOURCE_CATEGORIES

bp = Blueprint("learning", __name__)


def visible_resources_query(user):
    q = LearningResource.query
    if user.is_staff or user.has_role("trainer"):
        return q
    program_ids = [e.batch.program_id for e in user.enrollments if e.status in ("pending", "active", "completed")]
    return q.filter((LearningResource.program_id.is_(None)) | (LearningResource.program_id.in_(program_ids or [0])))


@bp.route("/")
@member_access_required
def index():
    cat = request.args.get("category")
    q = visible_resources_query(current_user)
    if cat in RESOURCE_CATEGORIES:
        q = q.filter_by(category=cat)
    else:
        cat = None
    return render_template("learning/index.html", resources=q.order_by(LearningResource.created_at.desc()).all(),
                           category=cat, categories=RESOURCE_CATEGORIES)


@bp.route("/file/<int:resource_id>")
@member_access_required
def download(resource_id):
    from flask import abort, current_app, send_from_directory
    res = visible_resources_query(current_user).filter(LearningResource.id == resource_id).first()
    if not res or not res.file_path:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], res.file_path, as_attachment=True)


@bp.route("/session-file/<int:session_id>")
@member_access_required
def session_file(session_id):
    from flask import abort, current_app, send_from_directory
    from ..extensions import db
    from ..models import Session, Enrollment
    s = db.get_or_404(Session, session_id)
    allowed = current_user.is_staff or current_user.has_role("trainer") or Enrollment.query.filter(
        Enrollment.user_id == current_user.id, Enrollment.batch_id == s.batch_id,
        Enrollment.status.in_(("pending", "active", "completed"))).first()
    if not allowed or not s.materials_path:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], s.materials_path, as_attachment=True)
