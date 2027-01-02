from urllib.parse import urlparse

from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app, session
from flask_login import login_user, logout_user, login_required, current_user
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from ..extensions import db, limiter
from wtforms.validators import DataRequired
from ..forms import RegisterForm, GoogleCompleteForm, LoginForm, ResetRequestForm, ResetPasswordForm, ProfileForm, ConfirmForm
from ..i18n import translate as t, get_locale
from ..models import User, Role, MemberProfile, Program, MEMBER, UserAvatar, SUPER_ADMIN, ADMIN, TRAINER
from ..models.base import utcnow
from ..services import send_mail, notify
from .. import free_month, human_check, leads
from ..contact import trainer_contact_url

REQ_TG = DataRequired(message="v.telegram_required")

bp = Blueprint("auth", __name__)


def _program_choices():
    lang = get_locale()
    return [(0, "—")] + [(p.id, p.t("name", lang)) for p in Program.query.filter_by(is_published=True).order_by(Program.sort_order)]


def _safe_next(target):
    if target and urlparse(target).netloc == "" and target.startswith("/"):
        return target
    return None


def prefill_from_test(form):
    """She took the speaking test before signing up (/level): her level is filled in, and she can change it."""
    from ..placement import guest
    guest.remember(request.args.get("test"))
    row = guest.waiting()
    form.from_test = bool(row)
    if row is not None and row.level_known:
        form.english_level.data = row.suggested_level


def _her_test(user):
    """The result page of the speaking test she took without an account, now saved to it; None without one. A problem
    here must never stand in the way of signing in."""
    from ..placement import guest
    try:
        a = guest.claim(user)
    except Exception:  # noqa: BLE001
        db.session.rollback()
        current_app.logger.exception("Saving a guest's speaking test failed")
        return None
    if a is None:
        return None
    session.pop("after_signup", None)
    flash(t("lvl.saved"), "success")
    return url_for("placement.result", attempt_id=a.id)


def _team_signup_alert(user, google=False):
    """Tell the team's marketing topic (Telegram) that someone joined. Name and country only, never the email."""
    from ..telegram import team
    pr = user.profile
    team.alert("marketing", f"🌸 عضوة جديدة سجّلت: {user.first_name}"
                            f"{' · ' + pr.country if pr and pr.country else ''}"
                            f"{' · عبر Google' if google else ''}"
                            f"{' · بدأت بجولة كضيفة' if session.get('guest') else ''}"
                            f"{' · المصدر: ' + leads.source_name(pr.signup_source, 'ar') if pr and pr.signup_source else ''}\nالعدد الكلي الآن: {User.query.count()}")


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("40 per minute", methods=["POST"])   # friends share one Wi-Fi, and a mobile network one address for many
def register():
    if current_user.is_authenticated:
        return redirect(url_for("member.dashboard"))
    form = RegisterForm()
    form.program_interest.choices = _program_choices()
    if request.method == "GET" and _safe_next(request.args.get("next")):
        session["after_signup"] = _safe_next(request.args.get("next"))   # e.g. a live session she chose on the homepage
    if request.method == "GET" and request.args.get("program"):
        form.program_interest.data = request.args.get("program", type=int)
        if request.args.get("next_batch"):      # "tell me about the next batch", pressed as a visitor
            session["want_course"] = form.program_interest.data
    if request.method == "GET":
        form.preferred_language.data = get_locale()   # the language she is reading the page in
    if request.method == "GET" and request.cookies.get("gc_a11y") == "1":
        form.a11y_mode.data = True
    human_error = False
    if request.method == "POST":
        human_ok = human_check.verify(request.form, request.remote_addr)
        human_error = not human_ok
    else:
        human_check.new_challenge()
        prefill_from_test(form)
    if form.validate_on_submit() and not human_error:
        email = form.email.data.strip().lower()
        if User.query.filter_by(email=email).first():
            flash(t("flash.email_taken"), "error")
        else:
            user = User(email=email, full_name=form.full_name.data.strip(),
                        role=Role.query.filter_by(name=MEMBER).first(),
                        preferred_language=form.preferred_language.data)
            user.set_password(form.password.data)
            user.profile = MemberProfile(
                country=form.country.data, english_level=form.english_level.data,
                learning_goals=",".join(form.goals.data or []),
                program_interest_id=form.program_interest.data or None, accepted_guidelines=True,
            telegram_username=form.telegram_username.data or None,
            a11y_mode=bool(form.a11y_mode.data))
            db.session.add(user)
            db.session.flush()
            leads.on_signup(user.profile)
            free_month.start(user)
            db.session.commit()
            _team_signup_alert(user)
            session["lang"] = user.preferred_language
            login_user(user)
            flash(t("flash.welcome", name=user.first_name), "success")
            return redirect(_her_test(user) or _after_signup())
    return render_template("auth/register.html", form=form, human_error=human_error,
                           turnstile_key=human_check.turnstile_site_key() if human_check.enabled() else None,
                           human_check_on=human_check.enabled(), human_question=human_check.question(get_locale()))


@bp.route("/human-code.svg")
def human_code():
    """The picture of the sign-up code (see app/human_check.py). Never cached: each visit has its own code."""
    if request.args.get("new"):
        human_check.new_code()
    resp = current_app.response_class(human_check.code_svg(), mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "no-store"
    return resp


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
                return redirect(_her_test(user) or _landing(request.args.get("next")))
        else:
            flash(t("flash.bad_login"), "error")
    return render_template("auth/login.html", form=form)


# ---------------------------------------------------------------- Sign in with Google
def _after_signup():
    """Where a new member lands: the live session she picked on the homepage (if any); otherwise
    her dashboard when she got the free month, the founding-member offer while it is open, then her dashboard."""
    target = _safe_next(session.pop("after_signup", None))
    if target and not _closed_tower(target):
        return target
    from ..founding import is_open
    if free_month.has_month(current_user):      # nothing to unlock: her page shows how the month renews
        return url_for("member.dashboard")
    return url_for("member.founding", welcome=1) if is_open() else url_for("member.dashboard")


def _closed_tower(target):
    """True when the page she was heading to sits in a tower that is still closed (app/towers.py): a new member
    must not land in Tower 2 while only Tower 1 is open, so she goes to her own page instead."""
    from ..towers import leads_to_closed_tower
    return leads_to_closed_tower(target, current_user)


def _landing(target):
    """Where to send her after signing in: the page she asked for, unless it is missing or inside a closed tower."""
    target = _safe_next(target)
    return target if target and not _closed_tower(target) else url_for("member.dashboard")


def _finish_login(user, remember=True):
    login_user(user, remember=remember)
    user.last_login_at = utcnow()
    db.session.commit()
    session["lang"] = user.preferred_language


@bp.route("/google")
@limiter.limit("20 per minute")
def google_start():
    from flask import abort
    from . import google
    if not google.enabled():
        abort(404)
    if current_user.is_authenticated:
        return redirect(url_for("member.dashboard"))
    state, nonce = google.new_state(), google.new_state()
    session["g_oauth"] = {"state": state, "next": _safe_next(request.args.get("next"))}
    return redirect(google.auth_url(state, nonce, get_locale()))


@bp.route("/google/callback")
@limiter.limit("20 per minute")
def google_callback():
    from flask import abort
    from . import google
    if not google.enabled():
        abort(404)
    saved = session.pop("g_oauth", None) or {}
    state = request.args.get("state", "")
    if not saved.get("state") or not secrets_equal(state, saved["state"]):
        flash(t("google.failed"), "error")
        return redirect(url_for("auth.login"))
    if request.args.get("error") or not request.args.get("code"):
        flash(t("google.cancelled"), "info")   # she pressed cancel on Google's page
        return redirect(url_for("auth.login"))
    try:
        ident = google.fetch_identity(request.args["code"])
    except google.GoogleError:
        current_app.logger.warning("Google sign-in failed", exc_info=True)
        flash(t("google.failed"), "error")
        return redirect(url_for("auth.login"))
    user = User.query.filter_by(google_sub=ident["sub"]).first()
    if user is None:
        user = User.query.filter_by(email=ident["email"]).first()
        if user is not None:
            if user.google_sub and user.google_sub != ident["sub"]:
                flash(t("google.other_account"), "error")
                return redirect(url_for("auth.login"))
            user.google_sub = ident["sub"]          # Google has verified this email, so link the existing account
    if user is not None:
        if not user.is_active_account:
            db.session.rollback()
            flash(t("flash.account_inactive"), "error")
            return redirect(url_for("auth.login"))
        _finish_login(user)
        return redirect(_her_test(user) or _landing(saved.get("next")))
    # New member: keep what Google told us (signed in the session cookie) and ask for the rest.
    session["g_pending"] = {"sub": ident["sub"], "email": ident["email"], "name": ident["name"],
                            "exp": int(utcnow().timestamp()) + 1800}
    return redirect(url_for("auth.google_complete"))


@bp.route("/google/complete", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def google_complete():
    pending = session.get("g_pending")
    if current_user.is_authenticated:
        return redirect(url_for("member.dashboard"))
    if not pending or pending.get("exp", 0) < utcnow().timestamp():
        session.pop("g_pending", None)
        flash(t("google.expired"), "info")
        return redirect(url_for("auth.register"))
    form = GoogleCompleteForm()
    form.program_interest.choices = _program_choices()
    if request.method == "GET":
        form.full_name.data = form.full_name.data or pending.get("name")
        form.program_interest.data = session.get("want_course") or 0
        form.preferred_language.data = get_locale()
        form.a11y_mode.data = request.cookies.get("gc_a11y") == "1"
        prefill_from_test(form)
    if form.validate_on_submit():
        if User.query.filter((User.email == pending["email"]) | (User.google_sub == pending["sub"])).first():
            session.pop("g_pending", None)
            flash(t("flash.email_taken"), "error")
            return redirect(url_for("auth.login"))
        import secrets
        user = User(email=pending["email"], google_sub=pending["sub"], full_name=form.full_name.data.strip(),
                    role=Role.query.filter_by(name=MEMBER).first(),
                    preferred_language=form.preferred_language.data)
        user.set_password(secrets.token_urlsafe(32))   # no password yet; "forgot password" can set one later
        user.profile = MemberProfile(
            country=form.country.data, english_level=form.english_level.data,
            learning_goals=",".join(form.goals.data or []),
            program_interest_id=form.program_interest.data or None, accepted_guidelines=True,
            telegram_username=form.telegram_username.data or None,
            a11y_mode=bool(form.a11y_mode.data))
        db.session.add(user)
        db.session.flush()
        leads.on_signup(user.profile)
        free_month.start(user)
        session.pop("g_pending", None)
        _finish_login(user)
        _team_signup_alert(user, google=True)
        flash(t("flash.welcome", name=user.first_name), "success")
        return redirect(_her_test(user) or _after_signup())
    return render_template("auth/google_complete.html", form=form, email=pending["email"])


def secrets_equal(a, b):
    import hmac
    return hmac.compare_digest(str(a), str(b))


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    form = ConfirmForm()
    if form.validate_on_submit():
        logout_user()
        flash(t("flash.logged_out"), "info")
    return redirect(url_for("main.home"))


def _serializer(by_team=False):
    # Links the team sends by hand (Telegram) get their own salt and a longer life than emailed ones.
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"],
                                  salt="password-reset-team" if by_team else "password-reset")


@bp.route("/reset", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def reset_request():
    form = ResetRequestForm()
    mail_on = bool(current_app.config.get("MAIL_SERVER"))
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        sent = False
        if user and mail_on:
            link = reset_link(user)
            sent = send_mail(user.email, "Girls' Castle — password reset", f"{link}\n\nThis link expires in 1 hour.")
        if user and not sent:
            # No mail server (or it failed): the team sends her a link by hand from her admin page.
            from ..telegram import team
            team.alert("moderation", f"🔑 {user.first_name} طلبت استعادة كلمة المرور ولم يصلها بريد.\n"
                                     f"افتحي صفحتها واضغطي «رابط استعادة كلمة المرور» ثم أرسليه لها على تلغرام"
                                     f"{' @' + user.profile.telegram_username if user.profile and user.profile.telegram_username else ''}:\n"
                                     f"{url_for('admin.member_detail', user_id=user.id, _external=True)}")
        if not mail_on:
            # same page whether or not the email exists
            return redirect(url_for("auth.reset_request", help=1))
        flash(t("flash.reset_sent"), "info")  # same message whether or not the email exists
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_request.html", form=form, show_help=request.args.get("help") == "1",
                           support_url=current_app.config.get("SUPPORT_CONTACT_URL")
                           or trainer_contact_url())


def reset_link(user, by_team=False):
    """A one-time link that lets `user` choose a new password. The token embeds part of the current hash,
    so it dies once the password changes. Emailed links last PASSWORD_RESET_MAX_AGE, team links TEAM_RESET_MAX_AGE."""
    token = _serializer(by_team).dumps({"id": user.id, "h": user.password_hash[-12:]})
    return url_for("auth.reset_token", token=token, _external=True)


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset_token(token):
    cfg = current_app.config
    try:
        try:
            data = _serializer().loads(token, max_age=cfg["PASSWORD_RESET_MAX_AGE"])
        except SignatureExpired:
            raise
        except BadSignature:
            data = _serializer(by_team=True).loads(token, max_age=cfg["TEAM_RESET_MAX_AGE"])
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
    tg_required = not user.has_role(SUPER_ADMIN, ADMIN, TRAINER)   # students: the course team follows up there
    if tg_required:
        form.telegram_username.validators = [REQ_TG] + list(form.telegram_username.validators)
        form.telegram_username.flags.required = True
    if request.method == "GET":
        form.country.data = user.profile.country
        form.telegram_username.data = user.profile.telegram_username
        form.goals.data = [g for g in (user.profile.learning_goals or "").split(",") if g]
        form.weekly_goal_sessions.data = user.profile.weekly_goal_sessions
        form.bio.data = user.profile.bio
        form.occupation.data = user.profile.occupation
        form.city.data = user.profile.city
        form.open_to_partners.data = user.profile.open_to_partners
        form.weekly_goal_minutes.data = user.profile.weekly_goal_minutes or 60
        form.a11y_mode.data = user.profile.a11y_mode
        form.show_on_honor.data = user.profile.show_on_honor
        form.show_progress.data = user.profile.show_progress
    if form.validate_on_submit():
        user.full_name = form.full_name.data.strip()
        user.preferred_language = form.preferred_language.data
        p = user.profile
        p.country = form.country.data
        p.telegram_username = (form.telegram_username.data or "").strip().lstrip("@") or None
        p.learning_goals = ",".join(form.goals.data or [])
        p.weekly_goal_sessions = form.weekly_goal_sessions.data or 2
        p.bio = form.bio.data
        p.occupation = (form.occupation.data or "").strip() or None
        p.city = (form.city.data or "").strip() or None
        p.open_to_partners = bool(form.open_to_partners.data)
        p.weekly_goal_minutes = form.weekly_goal_minutes.data or 60
        p.a11y_mode = bool(form.a11y_mode.data)
        p.show_on_honor = bool(form.show_on_honor.data)
        if user.has_role("member"):     # the choice is only on students' form
            p.show_progress = bool(form.show_progress.data)
        db.session.flush()
        from ..services import check_achievements
        check_achievements(user)        # e.g. the "distinguished profile" badge once everything is filled in
        db.session.commit()
        session["lang"] = user.preferred_language
        flash(t("flash.saved"), "success")
        return redirect(url_for("auth.profile"))
    return render_template("auth/profile.html", form=form, tg_required=tg_required)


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
