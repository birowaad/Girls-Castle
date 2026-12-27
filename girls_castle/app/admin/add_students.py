"""Add members to a Tower 1 batch from the admin (Abeer, 2026-12-20).

The admin (any batch) or the batch's own trainer picks members: search by name, email or Telegram username, tick
several at once, then choose the seat: "confirmed" opens the course for them straight away, "waiting for payment"
shows them the course card without its content. It is the same Enrollment as a seat she asks for herself, so seats,
"My courses", today's tasks, the trainer's daily board, grading, the clinic and the absence follow-up all work as
usual. Each member gets a notification on the platform and, when she linked Telegram, a message from the bot.
"""
import html

from flask import render_template, request, redirect, url_for, flash, abort
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import User, Role, Enrollment, MemberProfile, MEMBER
from ..services import notify
from .routes import bp, ALL_STAFF, _require_batch, _confirm

SEAT_CHOICES = ("active", "pending")
LIMIT = 40


def search_members(batch, q):
    """Members (not staff) matching q, minus those who already hold a seat in this batch."""
    taken = {e.user_id for e in batch.enrollments if e.status != "withdrawn"}
    query = User.query.join(Role).filter(Role.name == MEMBER).outerjoin(MemberProfile)
    q = (q or "").strip().lstrip("@")
    if q:
        like = f"%{q}%"
        query = query.filter(User.full_name.ilike(like) | User.email.ilike(like) | MemberProfile.telegram_username.ilike(like))
    rows = query.order_by(User.full_name).limit(LIMIT * 2).all()
    return [u for u in rows if u.id not in taken][:LIMIT]


def add_members(batch, user_ids, status):
    """Give each member a seat with this status. Returns (added, already) counts."""
    added = already = 0
    for uid in user_ids:
        u = db.session.get(User, uid)
        if u is None or not u.has_role(MEMBER):
            continue
        e = Enrollment.query.filter_by(user_id=u.id, batch_id=batch.id).first()
        if e is not None and (e.status in ("active", "completed") or e.status == status):
            already += 1
            continue
        if e is None:
            e = Enrollment(user_id=u.id, batch_id=batch.id, status=status)
            db.session.add(e)
        else:
            e.status = status
        batch.give_offer(e)
        db.session.flush()
        if status == "active":
            from ..contest import enrollment_changed
            enrollment_changed(e)
        _tell(u, batch, status)
        added += 1
    db.session.commit()
    return added, already


def _tell(user, batch, status):
    key = "notif.course_opened" if status == "active" else "notif.course_added_pending"
    link = url_for("courses.mine")
    notify(user.id, key, link, program=batch.program.name_en, program_ar=batch.program.name_ar, batch=batch.name)
    pr = user.profile
    from ..telegram import bot
    if not (bot.enabled() and pr and pr.telegram_chat_id):
        return
    from ..telegram.absence import lang_of
    lang = lang_of(user)
    name = batch.program.name_en if lang == "en" else batch.program.name_ar
    text = t("tg.course_opened" if status == "active" else "tg.course_added_pending", lang,
             name=html.escape(user.first_name or ""), program=html.escape(name), batch=html.escape(batch.name))
    bot.send(pr.telegram_chat_id, text, (t("mine.title", lang), bot.site_url() + link))


@bp.route("/batches/<int:batch_id>/add-students", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def add_students(batch_id):
    batch = _require_batch(batch_id)      # admins: any batch; a trainer: only the batches she teaches
    if batch.program.is_free:
        abort(404)
    if request.method == "POST":
        _confirm()
        status = request.form.get("status", "active")
        if status not in SEAT_CHOICES:
            abort(400)
        ids = [int(x) for x in request.form.getlist("user_id") if x.isdigit()]
        if not ids:
            flash(t("addst.pick_one"), "error")
            return redirect(url_for("admin.add_students", batch_id=batch.id, q=request.form.get("q", "")))
        added, already = add_members(batch, ids, status)
        flash(t("addst.added", n=added) + (" " + t("addst.already", n=already) if already else ""), "success")
        if batch.taken_count() > (batch.capacity or 0):
            flash(t("addst.over_capacity", taken=batch.taken_count(), cap=batch.capacity), "info")
        return redirect(url_for("admin.batch_detail", batch_id=batch.id))
    q = request.args.get("q", "")
    return render_template("admin/add_students.html", batch=batch, q=q, rows=search_members(batch, q),
                           confirm=ConfirmForm(), limit=LIMIT)
