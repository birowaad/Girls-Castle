from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from ..decorators import member_access_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Program, Batch, Enrollment, LEVELS
from ..services import notify

bp = Blueprint("programs", __name__)


@bp.route("/")
def index():
    # a member who already has a course (confirmed or waiting for payment) sees only her own courses, never the list
    # of open courses; the list is for a member with no course yet, to choose one (app/my_courses.py)
    from ..my_courses import has_tower1_course, sees_everything
    if current_user.is_authenticated and not sees_everything(current_user) and has_tower1_course(current_user):
        return redirect(url_for("courses.mine"))
    level = request.args.get("level")
    # Tower 1 only: the free Tower 2 courses (Phonetics, Shadowing) live in the learning center
    query = Program.query.filter_by(is_published=True).filter(Program.tower != 2).order_by(Program.sort_order, Program.id)
    programs = query.all()
    if level in LEVELS:
        programs = [p for p in programs if level in p.level_list()]
    else:
        level = None
    return render_template("programs/index.html", programs=programs, level=level, levels=LEVELS)


def _my_enrollments():
    if not current_user.is_authenticated:
        return {}
    return {e.batch_id: e for e in current_user.enrollments}


@bp.route("/<slug>")
def detail(slug):
    program = Program.query.filter_by(slug=slug, is_published=True).first_or_404()
    if program.is_free:   # a free Tower 2 course has no seats: straight to the course
        return redirect(url_for("courses.course", slug=slug))
    from ..my_courses import has_tower1_course, owns_program, sees_everything
    if (current_user.is_authenticated and not sees_everything(current_user) and not owns_program(current_user, program)
            and has_tower1_course(current_user)):
        return redirect(url_for("courses.mine"))   # she has her course: other courses stay out of sight
    return render_template("programs/detail.html", program=program, mine=_my_enrollments(), form=ConfirmForm())


@bp.route("/batch/<int:batch_id>/enroll", methods=["POST"])
@member_access_required
def enroll(batch_id):
    form = ConfirmForm()
    if not form.validate_on_submit():
        abort(400)
    batch = db.get_or_404(Batch, batch_id)
    existing = Enrollment.query.filter_by(user_id=current_user.id, batch_id=batch.id).first()
    if existing and existing.status != "withdrawn":
        flash(t("flash.already_enrolled"), "info")
    elif batch.status not in ("open", "upcoming"):
        flash(t("flash.batch_closed"), "error")
    elif batch.is_full():
        flash(t("flash.batch_full"), "error")
    else:
        if existing:
            existing.status = "pending"
            e = existing
        else:
            e = Enrollment(user_id=current_user.id, batch_id=batch.id, status="pending")
            db.session.add(e)
        db.session.flush()
        from ..contest import reserve_for
        discount = reserve_for(e)      # her weekly-contest discount (20%) goes on this seat, paid at 80%
        notify(current_user.id, "notif.enrolled", url_for("member.dashboard"),
               program=batch.program.name_en, program_ar=batch.program.name_ar, batch=batch.name)
        db.session.commit()
        from ..telegram import team
        gift = f"\n🏆 لديها خصم مسابقة الأسبوع {discount.percent}% (الكود {discount.code})" if discount else ""
        team.alert("courses", f"📚 طلب تسجيل جديد: {current_user.first_name} في {batch.program.name_ar} · {batch.name}\n"
                              f"المقاعد المتبقية: {batch.seats_left()}{gift}\nللتأكيد: لوحة الإدارة ← الدفعات")
        flash(t("flash.enrolled", batch=batch.name), "success")
        if discount:
            flash(t("contest.applied", pct=discount.percent, code=discount.code), "success")
    return redirect(url_for("programs.detail", slug=batch.program.slug))


@bp.route("/batch/<int:batch_id>/withdraw", methods=["POST"])
@login_required
def withdraw(batch_id):
    form = ConfirmForm()
    if not form.validate_on_submit():
        abort(400)
    e = Enrollment.query.filter_by(user_id=current_user.id, batch_id=batch_id).first_or_404()
    e.status = "withdrawn"
    from ..contest import enrollment_changed
    enrollment_changed(e)      # a contest discount on an unpaid seat goes back to her
    db.session.commit()
    flash(t("flash.withdrawn"), "info")
    return redirect(url_for("programs.detail", slug=e.batch.program.slug))
