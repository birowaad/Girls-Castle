from flask import Blueprint, render_template, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from ..extensions import db
from ..forms import ProgressForm, ConfirmForm
from ..i18n import translate as t
from ..models import Notification, ProgressRecord, Certificate
from ..services import member_stats, check_achievements

bp = Blueprint("member", __name__)


@bp.route("/")
@login_required
def dashboard():
    check_achievements(current_user)
    db.session.commit()
    stats = member_stats(current_user)
    from datetime import datetime
    from ..models import Program
    level = current_user.profile.english_level if current_user.profile else "A1-A2"
    mine = {b["batch"].program_id for b in stats["batches"]}
    suggestion = next((p for p in Program.query.filter_by(is_published=True).order_by(Program.sort_order)
                       if level in p.level_list() and p.id not in mine and p.open_batches()), None)
    hour = datetime.now().hour
    greeting = "member.morning" if hour < 12 else "member.afternoon" if hour < 18 else "member.evening"
    from ..models import PlacementAttempt, EventRSVP, Event
    from ..models.base import utcnow
    from ..courses.routes import course_progress
    courses = []
    for pid in sorted(mine):
        prog = db.session.get(Program, pid)
        if prog and prog.modules:
            courses.append({"program": prog, **course_progress(current_user.id, prog)})
    placement = (PlacementAttempt.query.filter_by(user_id=current_user.id)
                 .order_by(PlacementAttempt.created_at.desc()).first())
    my_events = (Event.query.join(EventRSVP).filter(EventRSVP.user_id == current_user.id, Event.starts_at >= utcnow())
                 .order_by(Event.starts_at).limit(4).all())
    return render_template("member/dashboard.html", s=stats, progress_form=ProgressForm(), confirm=ConfirmForm(),
                           suggestion=suggestion, greeting=greeting, courses=courses, placement=placement, my_events=my_events)


@bp.route("/activity", methods=["POST"])
@login_required
def log_activity():
    form = ProgressForm()
    if form.validate_on_submit():
        db.session.add(ProgressRecord(user_id=current_user.id, kind=form.kind.data, note=form.note.data.strip()))
        db.session.flush()
        check_achievements(current_user)
        db.session.commit()
        flash(t("flash.activity_logged"), "success")
    else:
        flash(t("v.required"), "error")
    return redirect(url_for("member.dashboard"))


@bp.route("/notifications/read", methods=["POST"])
@login_required
def read_notifications():
    if not ConfirmForm().validate_on_submit():
        abort(400)
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(url_for("member.dashboard"))


@bp.route("/certificate/<code>")
@login_required
def certificate(code):
    cert = Certificate.query.filter_by(code=code).first_or_404()
    if cert.user_id != current_user.id and not current_user.is_staff:
        abort(403)  # members only see their own records
    return render_template("member/certificate.html", cert=cert)
