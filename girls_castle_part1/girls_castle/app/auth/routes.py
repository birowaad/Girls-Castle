from datetime import timedelta
from datetime import timedelta
from urllib.parse import urlparse

from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app, session
from flask_login import login_user, logout_user, login_required, current_user
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from ..extensions import db, limiter
from ..forms import RegisterForm, LoginForm, ResetRequestForm, ResetPasswordForm, ProfileForm, ConfirmForm
from ..i18n import translate as t, get_locale
from ..models import User, Role, MemberProfile, Program, MEMBER, UserAvatar
from ..models.base import utcnow
from ..services import send_mail, notify

bp = Blueprint("auth", __name__)


def _program_choices():
    lang = get_locale()
    return [(0, "—")] + [(p.id, p.t("name", lang)) for p in Program.query.filter_by(is_published=True).order_by(Program.sort_order)]


def _safe_next(target):
    if target and urlparse(target).netloc == "" and target.startswith("/"):
        return target
    return None


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("member.dashboard"))
    form = RegisterForm()
    form.program_interest.choices = _program_choices()
    if request.method == "GET" and request.args.get("program"):
        form.program_interest.data = request.args.get("program", type=int)
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first():
            flash(t("flash.email_taken"), "error")
        else:
            user = User(email=email, full_name=form.full_name.data.strip(),
                        role=Role.query.filter_by(name=MEMBER).first(),
                        preferred_language=form.preferred_language.data,
                        trial_ends_at=utcnow() + timedelta(days=7))
            user.set_password(form.password.data)
            user.profile = MemberProfile(
                country=form.country.data, english_level=form.english_level.data,
                learning_goals=",".join(form.goals.data or []),
                program_interest_id=form.program_interest.data or None, accepted_guidelines=True)
            db.session.add(user)
            db.session.flush()
            notify(user.id, "notif.trial_started", "/membership")
            db.session.commit()
            session["lang"] = user.preferred_language
            login_user(user)
            flash(t("flash.welcome", name=user.first_name), "success")
            return redirect(url_for("member.dashboard"))
    return render_template("auth/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("member.dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user and user.check_password(form.password.data):
            if not user.is_active_account:
                flash(t("flash.account_inactive"), "error")
            else:
                login_user(user, remember=form.remember.data)
                user.last_login_at = utcnow()
                db.session.commit()
                session["lang"] = user.preferred_language
                return redirect(_safe_next(request.args.get("next")) or url_for("member.dashboard"))
        else:
            flash(t("flash.bad_login"), "error")
    return render_template("auth/login.html", form=form)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    form = ConfirmForm()
    if form.validate_on_submit():
        logout_user()
        flash(t("flash.logged_out"), "info")
    return redirect(url_for("main.home"))


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="password-reset")


@bp.route("/reset", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def reset_request():
    form = ResetRequestForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user:
            # The token embeds part of the current hash so it dies once the password changes.
            token = _serializer().dumps({"id": user.id, "h": user.password_hash[-12:]})
            link = url_for("auth.reset_token", token=token, _external=True)
            send_mail(user.email, "Girls' Castle — password reset", f"{link}\n\nThis link expires in 1 hour.")
        flash(t("flash.reset_sent"), "info")  # same message whether or not the email exists
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_request.html", form=form)


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset_token(token):
    try:
        data = _serializer().loads(token, max_age=current_app.config["PASSWORD_RESET_MAX_AGE"])
    except (BadSignature, SignatureExpired):
        flash(t("flash.reset_invalid"), "error")
        return redirect(url_for("auth.reset_request"))
    user = db.session.get(User, data.get("id"))
    if not user or user.password_hash[-12:] != data.get("h"):
        flash(t("flash.reset_invalid"), "error")
        return redirect(url_for("auth.reset_request"))
    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        db.session.commit()
        flash(t("flash.reset_done"), "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", form=form)


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    user = current_user
    if user.profile is None:
        user.profile = MemberProfile(accepted_guidelines=True)
    form = ProfileForm(obj=user)
    if request.method == "GET":
        form.country.data = user.profile.country
        form.telegram_username.data = user.profile.telegram_username
        form.goals.data = [g for g in (user.profile.learning_goals or "").split(",") if g]
        form.weekly_goal_sessions.data = user.profile.weekly_goal_sessions
        form.bio.data = user.profile.bio
    if form.validate_on_submit():
        user.full_name = form.full_name.data.strip()
        user.preferred_language = form.preferred_language.data
        p = user.profile
        p.country = form.country.data
        p.telegram_username = (form.telegram_username.data or "").strip().lstrip("@") or None
        p.learning_goals = ",".join(form.goals.data or [])
        p.weekly_goal_sessions = form.weekly_goal_sessions.data or 2
        p.bio = form.bio.data
        db.session.commit()
        session["lang"] = user.preferred_language
        flash(t("flash.saved"), "success")
        return redirect(url_for("auth.profile"))
    return render_template("auth/profile.html", form=form)


@bp.route("/profile/avatar", methods=["POST"])
@login_required
@limiter.limit("20 per hour")
def change_avatar():
    """Choose a built-in avatar, upload a photo, or remove the photo."""
    import secrets
    from flask import abort
    from ..avatars import PRESETS, process_photo
    if not ConfirmForm().validate_on_submit():
        abort(400)
    user = current_user
    if user.profile is None:
        user.profile = MemberProfile(accepted_guidelines=True)
    action = request.form.get("action")
    back = request.form.get("next") if (request.form.get("next") or "").startswith("/") else url_for("auth.profile")
    if action == "preset":
        n = request.form.get("preset", type=int)
        if n not in PRESETS:
            abort(400)
        user.profile.avatar = f"preset:{n}"
        UserAvatar.query.filter_by(user_id=user.id).delete()
    elif action == "upload":
        f = request.files.get("photo")
        if not f or not f.filename:
            flash(t("avatar.choose_file"), "error")
            return redirect(back)
        try:
            data = process_photo(f)
        except ValueError as exc:
            flash(t(str(exc)), "error")
            return redirect(back)
        row = db.session.get(UserAvatar, user.id) or UserAvatar(user_id=user.id, data=b"")
        row.data, row.mime = data, "image/webp"
        db.session.add(row)
        user.profile.avatar = "photo:" + secrets.token_hex(4)
    elif action == "remove":
        UserAvatar.query.filter_by(user_id=user.id).delete()
        user.profile.avatar = None
    else:
        abort(400)
    db.session.commit()
    flash(t("avatar.saved"), "success")
    return redirect(back)


@bp.route("/avatar/<int:user_id>")
@login_required
def avatar_image(user_id):
    """Profile photos are visible to signed-in members only."""
    from flask import abort, make_response
    row = db.session.get(UserAvatar, user_id)
    if not row:
        abort(404)
    resp = make_response(row.data)
    resp.headers["Content-Type"] = row.mime
    resp.headers["Cache-Control"] = "private, max-age=604800"  # the URL changes whenever the photo changes
    return resp
