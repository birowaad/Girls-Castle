from datetime import datetime, timezone

from ..extensions import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class BilingualMixin:
    """Helpers for columns stored as <field>_en / <field>_ar."""

    def t(self, field, lang="en"):
        value = getattr(self, f"{field}_{lang}", None)
        if not value:
            other = "ar" if lang == "en" else "en"
            value = getattr(self, f"{field}_{other}", None)
        return value or ""
