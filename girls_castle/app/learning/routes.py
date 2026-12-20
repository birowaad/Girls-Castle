from flask import Blueprint, render_template, request
from flask_login import login_required, current_user

from ..decorators import member_access_required

from ..models import LearningResource, RESOURCE_CATEGORIES, PAID_ENROLLMENT

bp = Blueprint("learning", __name__)


def visible_resources_query(user):
    q = LearningResource.query
    if user.is_staff or user.has_role("trainer"):
        return q
    # a course's own files and links open only once her payment for that course is confirmed (Tower 1)
    program_ids = [e.batch.program_id for e in user.enrollments if e.status in PAID_ENROLLMENT]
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
    from .challenges import board
    from ..towers import tower_profile
    from ..tower2 import summary as tower2_summary
    from ..tower2_courses import course_cards
    return render_template("learning/index.html", resources=q.order_by(LearningResource.created_at.desc()).all(),
                           category=cat, categories=RESOURCE_CATEGORIES, ch=board(current_user),
                           tp=tower_profile(current_user, 2), t2=tower2_summary(current_user),
                           t2_courses=course_cards(current_user))


@bp.route("/file/<int:resource_id>")
@member_access_required
def download(resource_id):
    from flask import abort
    res = visible_resources_query(current_user).filter(LearningResource.id == resource_id).first()
    if not res or not res.file_path:
        abort(404)
    from ..uploads import serve_upload
    return serve_upload(res.file_path)


@bp.route("/session-file/<int:session_id>")
@member_access_required
def session_file(session_id):
    from flask import abort
    from ..extensions import db
    from ..models import Session, Enrollment
    s = db.get_or_404(Session, session_id)
    allowed = current_user.is_staff or current_user.has_role("trainer") or Enrollment.query.filter(
        Enrollment.user_id == current_user.id, Enrollment.batch_id == s.batch_id,
        Enrollment.status.in_(PAID_ENROLLMENT)).first()
    if not allowed or not s.materials_path:
        abort(404)
    from ..uploads import serve_upload
    return serve_upload(s.materials_path)


from . import challenges  # noqa: E402,F401  (registers the weekly / monthly challenge pages)


@bp.route("/honor")
@member_access_required
def honor():
    """Tower 2 honour board: the most disciplined members this month, and classmates' progress this week."""
    from ..tower2 import honor_board, classmates, achievement
    from ..honor import opted_in
    offset = 1 if request.args.get("month") == "last" else 0
    return render_template("learning/honor.html", board=honor_board(offset=offset, me=current_user),
                           mates=classmates(), mine=achievement(current_user), offset=offset,
                           listed=opted_in(current_user))
