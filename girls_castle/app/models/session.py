from ..extensions import db
from .base import TimestampMixin

ATTENDANCE_STATUSES = ["present", "late", "absent", "excused"]


class Session(TimestampMixin, db.Model):
    """A live speaking session of a batch (Google Meet link stored as URL)."""
    __tablename__ = "sessions"
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id"), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    topic = db.Column(db.String(200))
    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    duration_minutes = db.Column(db.Integer, default=60)
    meeting_url = db.Column(db.String(500))
    materials_path = db.Column(db.String(300))
    notes = db.Column(db.Text)
    notes_published = db.Column(db.Boolean, default=False, nullable=False)
    # "lesson" (the course itself) or a specialist clinic (Tower 1): "clinic_grammar" / "clinic_pronunciation",
    # a short extra session where a specialist trainer works on the problems students flagged that week.
    kind = db.Column(db.String(24), default="lesson", nullable=False, server_default="lesson")

    batch = db.relationship("Batch", back_populates="sessions")
    attendance = db.relationship("Attendance", back_populates="session", cascade="all, delete-orphan")


CLINIC_KINDS = {"grammar": "clinic_grammar", "pronunciation": "clinic_pronunciation"}


class Attendance(TimestampMixin, db.Model):
    __tablename__ = "attendance"
    __table_args__ = (db.UniqueConstraint("session_id", "user_id", name="uq_attendance_session_user"),)
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    status = db.Column(db.String(12), nullable=False, default="present")
    recorded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    session = db.relationship("Session", back_populates="attendance")
    user = db.relationship("User", foreign_keys=[user_id])
