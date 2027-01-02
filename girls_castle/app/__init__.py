import logging

from flask import Flask, current_app, render_template, request, redirect, url_for, flash, jsonify

from config import Config
from .extensions import db, login_manager, migrate, csrf, limiter
from . import i18n


def _stamp_asset_version(app):
    """Add a short fingerprint of the CSS and JS files to ASSET_VERSION, so every deploy that changes
    them gives new ?v= links and a new service-worker cache. Phones then never keep an old stylesheet."""
    import hashlib
    import os
    h = hashlib.sha1()
    for folder in ("css", "js"):
        path = os.path.join(app.static_folder, folder)
        for name in sorted(os.listdir(path)) if os.path.isdir(path) else []:
            with open(os.path.join(path, name), "rb") as fh:
                h.update(name.encode() + fh.read())
    app.config["ASSET_VERSION"] = f"{app.config.get('ASSET_VERSION', '')}.{h.hexdigest()[:8]}"


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    _stamp_asset_version(app)
    if app.config.get("PROXY_HOPS"):
        from werkzeug.middleware.proxy_fix import ProxyFix
        hops = app.config["PROXY_HOPS"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops)
    logging.basicConfig(level=logging.INFO)

    db.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    limiter.init_app(app)
    i18n.load_translations(app)

    from . import models  # noqa: F401  (register tables)
    # Link all the tables to each other now, once, before the server starts answering. Left to the first requests,
    # several threads (gunicorn gthread) can do it at the same time and some requests then fail.
    from sqlalchemy.orm import configure_mappers
    try:
        configure_mappers()
    except Exception:
        app.logger.exception("STARTUP: linking the database models failed")
        raise

    @app.before_request
    def remember_seen():
        # absence follow-up: a member who opens any page is "present" today (written at most every 30 min)
        from flask_login import current_user
        if request.endpoint in (None, "static") or request.path.startswith(("/static", "/healthz", "/telegram/webhook")):
            return
        if not current_user.is_authenticated:
            if request.method == "GET":
                from .leads import remember_source
                remember_source()
            return
        from .telegram.absence import touch
        from .events.timing import parse_offset
        touch(current_user._get_current_object(), parse_offset(request.cookies.get("tzo")))
        from .streak import remember_day
        remember_day(current_user._get_current_object())

    @login_manager.unauthorized_handler
    def unauthorized():
        from .main.guest import guest_mode
        if request.method == "GET" and guest_mode():     # touring without an account: say what is behind this door
            return redirect(url_for("main.guest_door", next=request.path))
        flash(i18n.translate("flash.login_required"), "info")
        return redirect(url_for("auth.login", next=request.path))

    app.context_processor(i18n.template_helpers)
    from .decor import decor_for
    app.jinja_env.globals["decor_for"] = decor_for
    from .points import setting as point_value
    app.jinja_env.globals["point_value"] = point_value
    from .leads import source_name, waits_for_next
    app.jinja_env.globals["source_name"] = source_name          # where a member came from, in words
    app.jinja_env.globals["waits_for_next"] = waits_for_next    # she asked to hear about the next batch
    from .streak import days_word
    app.jinja_env.globals["days_word"] = days_word  # "7 أيام" / "21 يومًا"
    from .admin.nav import admin_menu
    app.jinja_env.globals["admin_menu"] = admin_menu
    from .events.timing import ev_local
    app.jinja_env.globals["ev_local"] = ev_local  # an event's UTC time in the member's own time zone
    from .courses.week_plan import due_text
    app.jinja_env.globals["due_text"] = due_text  # a task's deadline: Sudan time, then her own
    from .towers import tower_for, bar_towers, shows_tower_bar, tower_label, tower_open, tower_link_on
    from . import cheers
    cheers.register(app)     # the trainer's reactions and her "message the student" link
    from . import contact
    contact.register(app)    # "message the teacher" with a greeting already written
    app.jinja_env.globals["tower_label"] = tower_label
    app.jinja_env.globals["tower_open"] = tower_open          # is a tower open yet (admin setting, app/towers.py)
    app.jinja_env.globals["tower_link_on"] = tower_link_on    # does its card link for this visitor (team: always)
    app.jinja_env.globals["tower_for"] = tower_for            # which tower a page belongs to (0 = none)
    app.jinja_env.globals["bar_towers"] = bar_towers
    app.jinja_env.globals["shows_tower_bar"] = shows_tower_bar  # slim tower cards at the top of member pages

    import os

    @app.context_processor
    def photo_helper():
        folder = os.path.join(app.static_folder, "images")
        return {"photo_exists": lambda name: os.path.isfile(os.path.join(folder, name)),
                "google_signin": bool(app.config.get("GOOGLE_CLIENT_ID") and app.config.get("GOOGLE_CLIENT_SECRET"))}

    from .courses.tasks import LOCAL_OFFSET as _local_offset

    @app.context_processor
    def journey_helpers():
        from .journey import RANKS

        def hm(minutes):
            from .journey import fmt_hm
            return fmt_hm(minutes, i18n.get_locale())
        name_ar = app.config.get("COMPANION_NAME_AR", "دليلة")
        name_en = app.config.get("COMPANION_NAME_EN", "Dalila")
        def fmonth(d):
            from datetime import datetime
            if isinstance(d, datetime):        # a moment (UTC): the month it is in on the platform's day
                from .courses.tasks import local_day
                d = local_day(d)
            ms = i18n.AR_MONTHS if i18n.get_locale() == "ar" else i18n.EN_MONTHS
            return f"{ms[d.month - 1]} {d.year}"
        from .honor import describe
        return {"hm": hm, "ranks": RANKS, "companion_name": name_ar if i18n.get_locale() == "ar" else name_en,
                "fmonth": fmonth, "describe": describe, "local_offset": _local_offset}

    from .main.routes import bp as main_bp
    from .auth.routes import bp as auth_bp
    from .programs.routes import bp as programs_bp
    from .community.routes import bp as community_bp
    from .member.routes import bp as member_bp
    from .learning.routes import bp as learning_bp
    from .admin.routes import bp as admin_bp
    from .admin import daily_tasks  # noqa: F401  (trainer's daily task board per course)
    from .admin import done_log  # noqa: F401  (record of finished tasks per course and student)
    from .admin import program_routes  # noqa: F401  (delete / archive a programme)
    from .admin import week_plan  # noqa: F401  (a course's weekly plan: template + one form per week)
    from .admin import wheel_routes  # noqa: F401  (question wheel: topics and their schedule)
    from .admin import tower_challenge_routes  # noqa: F401  (monthly tower challenges between students)
    from .admin import member_routes  # noqa: F401  (add / edit / delete a member account)
    from .admin import lead_routes  # noqa: F401  (who wants the next course, where members come from)
    from .admin import cheer_routes  # noqa: F401  (the trainer reacts to a finished task)
    from .admin import course_feedback_routes  # noqa: F401  (end-of-course survey: numbers, answers, testimonials)
    from .member import course_feedback_routes as _member_feedback  # noqa: F401  (the survey and her testimonial)
    from .courses import circle  # noqa: F401  (each batch's own small community)
    from .community import hall  # noqa: F401  (the castle community, for every member)
    from .admin import recording_routes  # noqa: F401  (delete a member's voice recordings)
    from .placement.routes import bp as placement_bp
    from .placement.guest import bp as level_bp
    from .practice.routes import bp as practice_bp
    from .events.routes import bp as events_bp
    from .bookclub.routes import bp as bookclub_bp
    from .courses.routes import bp as courses_bp
    from .coach.routes import bp as coach_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(programs_bp, url_prefix="/programs")
    app.register_blueprint(community_bp, url_prefix="/community")
    app.register_blueprint(member_bp, url_prefix="/my-castle")
    app.register_blueprint(learning_bp, url_prefix="/learning")
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(placement_bp, url_prefix="/placement")
    app.register_blueprint(level_bp)            # /level: the same test without an account
    app.register_blueprint(practice_bp, url_prefix="/practice")
    app.register_blueprint(events_bp, url_prefix="/events")
    from .wheel import bp as wheel_bp
    from .wheel.bank import KINDS as WHEEL_KINDS
    app.jinja_env.globals["wheel_kinds"] = WHEEL_KINDS
    app.register_blueprint(wheel_bp, url_prefix="/questions")   # the question wheel
    app.register_blueprint(bookclub_bp, url_prefix="/book-club")
    app.register_blueprint(courses_bp, url_prefix="/courses")
    app.register_blueprint(coach_bp)
    from .companion.routes import bp as companion_bp
    app.register_blueprint(companion_bp)
    from .telegram.routes import bp as telegram_bp
    app.register_blueprint(telegram_bp)

    for code in (401, 403, 404, 413, 429, 500):
        app.register_error_handler(code, _error_handler(code))

    from flask_wtf.csrf import CSRFError
    app.register_error_handler(CSRFError, _stale_page)

    @app.after_request
    def security_headers(resp):
        if request.endpoint in FRESH_PAGES:     # "Back" must not show a task as not done from an old copy
            resp.headers.setdefault("Cache-Control", "no-store")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp

    from .cli import register_cli
    register_cli(app)

    # Session reminders run in the background of each web worker (deduplicated in the database).
    if app.config.get("REMINDERS_ENABLED") and not app.config.get("TESTING"):
        import os
        import sys
        if "gunicorn" in os.path.basename(sys.argv[0] if sys.argv else "") or os.environ.get("RUN_REMINDERS") == "1":
            from .telegram.reminders import start_background_loop
            start_background_loop(app)
    return app


# pages that show what she has finished: never shown from the browser's saved copy
FRESH_PAGES = {"courses.course", "member.dashboard", "member.done", "courses.circle", "member.streak", "member.ranking",
               "member.course_feedback", "member.week_survey", "member.course_review"}


def _stale_page(error):
    """A form or a script sent an old security token (she signed in again since the page opened). Scripts get a fresh
    token and send again by themselves (static/js/save.js); a form of ours goes back to its page with a clear message."""
    from urllib.parse import urlparse
    from flask_wtf.csrf import generate_csrf
    message = i18n.translate("error.stale_page")
    if request.is_json or request.headers.get("X-CSRFToken") is not None:
        return jsonify({"ok": False, "error": message, "csrf": generate_csrf()}), 400
    if request.blueprint == "auth":
        # Some in-app browsers (Telegram, Facebook...) keep no cookies, so sign-up can never get through there: no
        # flash message would survive either. Say so on the spot and offer the way out to her own browser.
        if current_app.config["SESSION_COOKIE_NAME"] not in request.cookies:
            return render_template("auth/no_cookies.html"), 400
        if not request.referrer:            # in-app browsers may drop the referrer: back to the same form
            flash(message, "error")
            return redirect(request.full_path if request.query_string else request.path)
    back = urlparse(request.referrer or "")
    if back.netloc != request.host or not back.path.startswith("/") or back.path.startswith("//"):
        return error        # not sent from one of our pages: refused as before
    flash(message, "error")
    return redirect(back.path + (f"?{back.query}" if back.query else ""))


def _error_handler(code):
    def handler(error):
        if code == 500:
            db.session.rollback()
        return render_template("error.html", code=code), code
    return handler
