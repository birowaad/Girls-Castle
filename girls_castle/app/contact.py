"""Where members reach the teacher (Ms. Ibtihal) about subscribing, paying and payment confirmation.

One link for the whole site: the membership page, course pages without their own contact link, and the
"forgot password" help all use it. The admin changes it at Admin > Members > Subscription contact; until she
does, it is TRAINER_CONTACT_URL from config. The community channel / group links (footer etc.) are separate.
"""
import re
from urllib.parse import quote

from flask import current_app, g, has_app_context

from .extensions import db
from .i18n import translate as t

SETTING_KEY = "trainer_contact_url"
_HANDLE = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})$")


def normalize(raw):
    """'@name', 'name', 't.me/name' or any https link -> a full https link. None if it is none of them."""
    raw = (raw or "").strip()
    if not raw:
        return None
    m = _HANDLE.match(raw)
    if m:
        return f"https://t.me/{m.group(1)}"
    if raw.startswith(("t.me/", "telegram.me/", "wa.me/")):
        raw = "https://" + raw
    if raw.startswith("http://"):
        raw = "https://" + raw[len("http://"):]
    if re.match(r"^https://[^\s/]+\.[^\s/]+(/\S*)?$", raw) and len(raw) <= 200:
        return raw
    return None


def saved_value():
    """The admin's saved link, or None."""
    if not has_app_context():
        return None
    if "_trainer_contact" not in g:
        from .models import SiteSetting
        try:
            row = db.session.get(SiteSetting, SETTING_KEY)
        except Exception:      # table not created yet (before the migration runs)
            db.session.rollback()
            row = None
        g._trainer_contact = row.value if row else None
    return g._trainer_contact


def trainer_contact_url():
    """The link members use to message the teacher (admin setting, else config)."""
    url = saved_value() or (current_app.config.get("TRAINER_CONTACT_URL") if has_app_context() else None)
    return normalize(url) or (url or None)


def handle(url=None):
    """'@name' for a t.me link, else None (to show the handle next to the button)."""
    m = re.match(r"^https://t\.me/([A-Za-z][A-Za-z0-9_]{3,31})/?$", url or trainer_contact_url() or "")
    return "@" + m.group(1) if m else None


def with_text(url, text):
    """The same chat with a message already written, for her to edit and send. Only a Telegram username or phone number
    takes one (core.telegram.org/api/links); any other link is returned as it is."""
    if re.fullmatch(r"https://t\.me/([A-Za-z][A-Za-z0-9_]{3,31}|\+[0-9]{6,15})/?", url or ""):
        return f"{url.rstrip('/')}?text={quote(text)}"
    return url


def teacher_link(level=None, program=None, course=None):
    """«Message the teacher» for a visitor or a member who took the level test or asked for the next course: the
    teacher's chat with a greeting that says her first name, her level and the course, and nothing else about her.
    None when no contact is set. `program` uses that programme's own contact when it has one."""
    from flask_login import current_user
    from .i18n import get_locale
    url = program.contact_link() if program else trainer_contact_url()
    if not url:
        return None
    if level is None and current_user.is_authenticated:
        level = tested_level(current_user)
    course = course or (program.t("name", get_locale()) if program else None)
    parts = [t("teacher.hi_name", name=current_user.first_name) if current_user.is_authenticated else t("teacher.hi")]
    if level:
        parts.append(t("teacher.my_level", level=level))
    parts.append(t("teacher.want", course=course) if course else t("teacher.want_any"))
    return with_text(url, " ".join(parts))


def tested_level(user):
    """What her last level test said, in words for a message ("B1", or the course level), or None."""
    from .models import PlacementAttempt
    from .placement.level import cefr_of
    a = PlacementAttempt.query.filter_by(user_id=user.id).order_by(PlacementAttempt.created_at.desc()).first()
    if a is None or not (a.level_known or a.status == "confirmed"):
        return None
    return cefr_of(a) or t(f"level.{a.confirmed_level or a.suggested_level}")


def register(app):
    app.jinja_env.globals["teacher_link"] = teacher_link
    app.jinja_env.globals["trainer_contact_link"] = trainer_contact_url


def save(raw):
    """Save the admin's value. Empty = back to the default. Returns False if it is not a usable link."""
    from .models import SiteSetting
    row = db.session.get(SiteSetting, SETTING_KEY)
    if not (raw or "").strip():
        if row is not None:
            db.session.delete(row)
        g.pop("_trainer_contact", None)
        return True
    url = normalize(raw)
    if not url:
        return False
    if row is None:
        db.session.add(SiteSetting(key=SETTING_KEY, value=url))
    else:
        row.value = url
    g.pop("_trainer_contact", None)
    return True
