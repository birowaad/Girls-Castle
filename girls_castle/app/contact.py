"""Where members reach the teacher (Ms. Ibtihal) about subscribing, paying and payment confirmation.

One link for the whole site: the membership page, course pages without their own contact link, and the
"forgot password" help all use it. The admin changes it at Admin > Members > Subscription contact; until she
does, it is TRAINER_CONTACT_URL from config. The community channel / group links (footer etc.) are separate.
"""
import re

from flask import current_app, g, has_app_context

from .extensions import db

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
