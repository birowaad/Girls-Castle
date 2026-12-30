from functools import wraps

from flask import abort
from flask_login import current_user

from .extensions import login_manager


def role_required(*roles):
    """Server-side role check. Hidden buttons are never the only protection."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if not current_user.has_role(*roles):
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def member_access_required(view, allowed=lambda user: user.has_full_access):
    """Members, staff and accounts in their 7-day trial. Expired trials go to the membership page."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        from flask import redirect, url_for, flash, request, jsonify
        from .i18n import translate
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if not allowed(current_user):
            if request.is_json or request.method == "POST" and request.headers.get("X-CSRFToken"):
                return jsonify({"error": translate("membership.locked")}), 403
            flash(translate("membership.locked"), "info")
            return redirect(url_for("main.membership"))
        return view(*args, **kwargs)
    return wrapped


def community_access_required(view):
    """The castle community: everyone above, and any student with a confirmed seat in a paid course."""
    from .founding import in_paid_course
    return member_access_required(view, lambda user: user.has_full_access or in_paid_course(user))


def _has_seat(user, slug=None, lesson_id=None, file_id=None, challenge_id=None):
    """Her payment is confirmed for the paid course this page belongs to; for a page of no single course, for any."""
    from .extensions import db
    from .founding import in_paid_course
    from .models import Challenge, Lesson, LessonFile, Program
    if slug is lesson_id is file_id is challenge_id is None:
        return in_paid_course(user)
    if file_id is not None:
        f = db.session.get(LessonFile, file_id)
        lesson_id = f.lesson_id if f else None
    if slug is not None:
        program = Program.query.filter_by(slug=slug).first()
    elif challenge_id is not None:
        c = db.session.get(Challenge, challenge_id)
        program = c.program if c else None
    else:
        ls = db.session.get(Lesson, lesson_id) if lesson_id is not None else None
        program = ls.module.program if ls else None
    return bool(program and not program.is_free
                and any(e.paid and e.batch.program_id == program.id for e in user.enrollments))


def course_access_required(view):
    """Pages of a course: everyone with full access, and a student with a confirmed seat in this paid course, also after
    her free month or membership ended (she paid for the course, not for the month). The view still checks the seat.
    Free courses and free challenges stay for members."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        ids = {k: kwargs[k] for k in ("slug", "lesson_id", "file_id", "challenge_id") if k in kwargs}
        return member_access_required(view, lambda user: user.has_full_access or _has_seat(user, **ids))(*args, **kwargs)
    return wrapped
