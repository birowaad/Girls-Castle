"""Absence follow-up: one row per warm Telegram message sent to a student who has been away from her course."""
from ..extensions import db
from .base import utcnow


class AbsenceNudge(db.Model):
    """`anchor` is the day of her last activity, so the ladder restarts each time she comes back and later
    disappears again. `step` is the absence day the message belongs to (2, 3, 7, 14), 0 when she replied
    to the bot (that stops the ladder for this absence) and -1 for the welcome-back message."""
    __tablename__ = "absence_nudges"
    __table_args__ = (db.UniqueConstraint("user_id", "anchor", "step", name="uq_absence_nudge"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_absence_nudges_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    anchor = db.Column(db.Date, nullable=False)
    step = db.Column(db.Integer, nullable=False)
    telegram_ok = db.Column(db.Boolean, default=False, nullable=False)
    sent_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    user = db.relationship("User")
