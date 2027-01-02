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
    level = request.args.get("level")
    # Tower 1 only: the free Tower 2 courses (Phonetics, Shadowing) live in the learning center
    query = Program.query.filter_by(is_published=True).filter(Program.tower != 2).order_by(Program.sort_order, Program.id)
    programs = query.all()
    if level in LEVELS:
        programs = [p for p in programs if level in p.level_list()]
    else:
        level = None
    from ..courses.pulse import course_pulse
    from ..feedback.reviews import public, quotes
    return render_template("programs/index.html", quotes=quotes(), reviews=public("course", limit=6), pulse=course_pulse(current_user), programs=programs, level=level, levels=LEVELS)


def _my_enrollments():
    if not current_user.is_authenticated:
        return {}
    return {e.batch_id: e for e in current_user.enrollments}


@bp.route("/<slug>")
def detail(slug):
    program = Program.query.filter_by(slug=slug, is_published=True).first_or_404()
    if program.is_free:   # a free Tower 2 course has no seats: straight to the course
        return redirect(url_for("courses.course", slug=slug))
    mine = _my_enrollments()
    no_seat = not any(b.id in mine and mine[b.id].status in ("pending", "active") for b in program.batches)
    offer_next = no_seat and all(b.is_full() for b in program.open_batches())    # nothing to book: keep her interest
    from ..feedback.reviews import public
    return render_template("programs/detail.html", reviews=public("course", program), program=program, mine=mine, form=ConfirmForm(), offer_next=offer_next)


@bp.route("/<slug>/next-batch", methods=["POST"])
@login_required
def next_batch(slug):
    """«Tell me about the next batch»: saves her interest for the team (app/leads.py), or takes it back."""
    if not ConfirmForm().validate_on_submit():
        abort(400)
    program = Program.query.filter_by(slug=slug, is_published=True).first_or_404()
    if program.is_free or current_user.profile is None:
        abort(404)
    if request.form.get("off"):
        current_user.profile.course_interest_at = None
        db.session.commit()
        flash(t("lead.removed"), "info")
    else:
        from ..leads import ask_next_course
        ask_next_course(current_user, program)
        flash(t("lead.thanks"), "success")
    return redirect(url_for("programs.detail", slug=slug, _anchor="next-batch"))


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
            existing.discount_percent = 0      # a new request: today's offer, not the one of her old request
            e = existing
        else:
            e = Enrollment(user_id=current_user.id, batch_id=batch.id, status="pending")
            db.session.add(e)
        batch.give_offer(e)
        db.session.flush()
        from ..contest import reserve_for
        discount = reserve_for(e)      # her weekly-contest discount (20%) goes on this seat, paid at 80%
        notify(current_user.id, "notif.enrolled", url_for("member.dashboard"),
               program=batch.program.name_en, program_ar=batch.program.name_ar, batch=batch.name)
        db.session.commit()
        from ..telegram import team
        gift = f"\n🏆 لديها خصم مسابقة الأسبوع {discount.percent}% (الكود {discount.code})" if discount else ""
        if e.discount_percent and not discount:
            gift = f"\n🏷️ مقعدها بخصم {e.discount_percent}%"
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
