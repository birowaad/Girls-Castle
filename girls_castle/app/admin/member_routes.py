"""Admin > Members: add an account by hand, correct her details, and delete or deactivate an account.

Same rules as deleting a programme (program_routes.py): a permanent delete is only allowed while the account holds
nothing the platform must keep (paid seats, certificates, lesson progress, posts, attendance, challenge entries,
events she hosts, feedback she wrote). Otherwise the team can only deactivate it: she can no longer sign in and
everything stays, so it can be switched back on.

Who may do what: admins and the super admin only. Admin accounts can only be edited or removed by the super admin,
nobody removes her own account, and the last super admin / last active admin can never be removed or deactivated.
Every add, edit and delete is written to the app log (who, whom, what).
"""
import secrets

from flask import render_template, redirect, url_for, flash, abort, request, current_app
from flask_login import current_user
from sqlalchemy import select, update, delete

from ..decorators import role_required
from ..extensions import db
from ..forms import AdminMemberForm, ConfirmForm
from ..i18n import translate as t
from ..models import (User, Role, MemberProfile, Enrollment, Certificate, LessonProgress, Post, Comment, CirclePost, Attendance,
                      ChallengeEntry, Event, EventTemplate, Feedback, Notification, PlacementAttempt,
                      SUPER_ADMIN, ADMIN, TRAINER, MEMBER, PAID_ENROLLMENT)
from ..models.base import utcnow
from ..services import notify
from .routes import bp, STAFF, _confirm, _member_page

# Counts that stop a permanent delete (the rest is personal data that goes with the account).
KEEP_KEYS = ("paid", "certificates", "lessons", "posts", "attendance", "entries", "hosted", "feedback_given")
INFO_KEYS = ("pending", "placements", "notifications")


def _audit(action, user):
    current_app.logger.info("ACCOUNT %s: user %s (%s) by admin %s", action, user.id, user.email, current_user.id)


def _staff_left(exclude_id):
    """Active admin accounts (super admin + admin) other than `exclude_id`."""
    return (User.query.join(Role).filter(Role.name.in_(STAFF), User.is_active_account.is_(True), User.id != exclude_id)
            .count())


def _supers_left(exclude_id):
    return User.query.join(Role).filter(Role.name == SUPER_ADMIN, User.id != exclude_id).count()


def can_edit(user):
    """Admins edit members and trainers; only the super admin edits admin accounts."""
    return current_user.has_role(SUPER_ADMIN) or not user.has_role(SUPER_ADMIN, ADMIN)


def remove_block(user):
    """Why this account can't be deleted or deactivated by the current admin (a translation key), or None."""
    if user.id == current_user.id:
        return "acct.block_self"
    if not can_edit(user):
        return "acct.block_admin"
    if user.has_role(SUPER_ADMIN) and not _supers_left(user.id):
        return "acct.block_last_super"
    if user.has_role(*STAFF) and not _staff_left(user.id):
        return "acct.block_last_admin"
    return None


def account_usage(user):
    uid = user.id
    seats = Enrollment.query.filter_by(user_id=uid)
    u = {
        "paid": seats.filter(Enrollment.status.in_(PAID_ENROLLMENT)).count(),
        "pending": seats.filter(Enrollment.status.notin_(PAID_ENROLLMENT)).count(),
        "certificates": Certificate.query.filter_by(user_id=uid).count(),
        "lessons": LessonProgress.query.filter_by(user_id=uid).count(),
        "posts": Post.query.filter_by(author_id=uid).count() + Comment.query.filter_by(author_id=uid).count()
        + CirclePost.query.filter_by(author_id=uid).count(),
        "attendance": Attendance.query.filter_by(user_id=uid).count(),
        "entries": ChallengeEntry.query.filter_by(user_id=uid).count(),
        "hosted": Event.query.filter_by(created_by_id=uid).count() + EventTemplate.query.filter_by(host_id=uid).count(),
        "feedback_given": Feedback.query.filter_by(author_id=uid).count(),
        "placements": PlacementAttempt.query.filter_by(user_id=uid).count(),
        "notifications": Notification.query.filter_by(user_id=uid).count(),
    }
    u["can_delete"] = not any(u[k] for k in KEEP_KEYS)
    return u


def _children(table):
    """(child table, FK column) for every column in the schema that points at `table`."""
    out = []
    for child in db.metadata.sorted_tables:
        for col in child.columns:
            if any(fk.column.table is table for fk in col.foreign_keys):
                out.append((child, col))
    return out


def _remove(table, ids, depth=0):
    """Delete rows `ids` of `table` and everything that hangs on them: an optional link (nullable column) is cleared,
    a row that can't live without them is removed the same way. Read from the schema, so new tables are covered too."""
    ids = [i for i in ids if i is not None]
    if not ids or depth > 6:
        return
    pk = list(table.primary_key.columns)[0]
    for child, col in _children(table):
        if child is table and col is pk:
            continue
        if col.nullable and not col.primary_key:
            db.session.execute(update(child).where(col.in_(ids)).values({col.name: None}))
        else:
            cpk = list(child.primary_key.columns)
            if len(cpk) == 1 and cpk[0] is not col:
                child_ids = db.session.execute(select(cpk[0]).where(col.in_(ids))).scalars().all()
                _remove(child, child_ids, depth + 1)
            db.session.execute(delete(child).where(col.in_(ids)))
    db.session.execute(delete(table).where(pk.in_(ids)))


def delete_account(user):
    db.session.flush()
    _remove(User.__table__, [user.id])
    db.session.expire_all()


def _role_choices(form):
    """Admins add members and trainers; the super admin can also make admin accounts."""
    allowed = [MEMBER, TRAINER] + ([ADMIN, SUPER_ADMIN] if current_user.has_role(SUPER_ADMIN) else [])
    form.role.choices = [(r, f"role.{r}") for r in allowed]


@bp.route("/members/new", methods=["GET", "POST"])
@role_required(*STAFF)
def member_new():
    form = AdminMemberForm()
    _role_choices(form)
    if request.method == "GET":
        form.country.data, form.preferred_language.data = "sudan", "ar"
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first():
            form.email.errors.append("flash.email_taken")
        else:
            from datetime import timedelta
            user = User(email=email, full_name=form.full_name.data.strip(),
                        role=Role.query.filter_by(name=form.role.data).first(),
                        preferred_language=form.preferred_language.data,
                        trial_ends_at=utcnow() + timedelta(days=User.TRIAL_DAYS))
            user.set_password(form.password.data or secrets.token_urlsafe(24))
            user.profile = MemberProfile(country=form.country.data, english_level=form.english_level.data,
                                         telegram_username=form.telegram_username.data or None,
                                         accepted_guidelines=True)
            db.session.add(user)
            db.session.flush()
            notify(user.id, "notif.trial_started", "/membership")
            db.session.commit()
            _audit("created", user)
            if form.password.data:
                flash(t("acct.created", name=user.first_name), "success")
                return redirect(url_for("admin.member_detail", user_id=user.id))
            # no password chosen: hand the team a 48-hour link to send her (same as Admin > member > reset link)
            from ..auth.routes import reset_link
            flash(t("acct.created_link", name=user.first_name), "success")
            return _member_page(user, reset_url=reset_link(user, by_team=True))
    return render_template("admin/member_form.html", form=form, user=None)


@bp.route("/members/<int:user_id>/edit", methods=["GET", "POST"])
@role_required(*STAFF)
def member_edit(user_id):
    user = db.get_or_404(User, user_id)
    if not can_edit(user):
        abort(403)
    form = AdminMemberForm(obj=user)
    del form.role, form.password   # role has its own control on the list (super admin); password via reset link
    if request.method == "GET" and user.profile:
        p = user.profile
        form.telegram_username.data = p.telegram_username
        form.country.data, form.english_level.data = p.country, p.english_level
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter(User.email == email, User.id != user.id).first():
            form.email.errors.append("flash.email_taken")
        else:
            user.full_name, user.email = form.full_name.data.strip(), email
            user.preferred_language = form.preferred_language.data
            if not user.profile:
                user.profile = MemberProfile(accepted_guidelines=True)
            user.profile.telegram_username = form.telegram_username.data or None
            user.profile.country, user.profile.english_level = form.country.data, form.english_level.data
            db.session.commit()
            _audit("edited", user)
            flash(t("flash.saved"), "success")
            return redirect(url_for("admin.member_detail", user_id=user.id))
    return render_template("admin/member_form.html", form=form, user=user)


@bp.route("/members/<int:user_id>/delete", methods=["GET", "POST"])
@role_required(*STAFF)
def member_delete(user_id):
    user = db.get_or_404(User, user_id)
    block = remove_block(user)
    usage = account_usage(user)
    if request.method == "POST":
        _confirm()
        if block:
            abort(403)
        if not usage["can_delete"]:
            abort(409)   # she has data the platform keeps: deactivate only
        name = user.full_name
        _audit("deleted", user)
        delete_account(user)
        db.session.commit()
        flash(t("acct.deleted", name=name), "info")
        return redirect(url_for("admin.members"))
    return render_template("admin/member_delete.html", user=user, usage=usage, block=block,
                           keep_keys=KEEP_KEYS, info_keys=INFO_KEYS, confirm=ConfirmForm())


@bp.route("/members/<int:user_id>/deactivate", methods=["POST"])
@role_required(*STAFF)
def member_deactivate(user_id):
    """Switch an account off (she can't sign in, everything stays) or back on."""
    _confirm()
    user = db.get_or_404(User, user_id)
    if user.is_active_account and remove_block(user):
        abort(403)
    if not user.is_active_account and not can_edit(user):
        abort(403)
    user.is_active_account = not user.is_active_account
    db.session.commit()
    _audit("activated" if user.is_active_account else "deactivated", user)
    flash(t("acct.reactivated" if user.is_active_account else "acct.deactivated"), "success")
    return redirect(url_for("admin.member_detail", user_id=user.id))
