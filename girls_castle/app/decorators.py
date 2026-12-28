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
