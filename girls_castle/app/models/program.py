from sqlalchemy.orm import deferred

from ..extensions import db
from .base import TimestampMixin, BilingualMixin

BATCH_STATUSES = ["upcoming", "open", "running", "completed", "cancelled"]
ENROLLMENT_STATUSES = ["pending", "active", "completed", "withdrawn"]


class Instructor(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "instructors"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True)
    display_name = db.Column(db.String(120), nullable=False)
    bio_en = db.Column(db.Text)
    bio_ar = db.Column(db.Text)
    # handwritten signature (transparent PNG) printed on certificates; loaded only when needed
    signature = deferred(db.Column(db.LargeBinary))
    signature_at = db.Column(db.DateTime)
    signature_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_instructors_signature_by"))
    is_founder = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())  # signs the left slot
    user = db.relationship("User", foreign_keys=[user_id])

    @property
    def has_signature(self):
        return self.signature_at is not None


class Program(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "programs"
    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(80), unique=True, nullable=False)
    name_en = db.Column(db.String(120), nullable=False)
    name_ar = db.Column(db.String(120), nullable=False)
    summary_en = db.Column(db.Text)
    summary_ar = db.Column(db.Text)
    focus_en = db.Column(db.Text)  # one objective per line
    focus_ar = db.Column(db.Text)
    levels = db.Column(db.String(40), nullable=False, default="A1-A2")  # comma separated LEVELS
    duration_weeks = db.Column(db.Integer, default=6)
    is_published = db.Column(db.Boolean, default=True, nullable=False)
    sort_order = db.Column(db.Integer, default=0)
    # the trainer who signs certificates earned by finishing the course online
    lead_instructor_id = db.Column(db.Integer, db.ForeignKey("instructors.id", name="fk_programs_lead_instructor"))
    lead_instructor = db.relationship("Instructor", foreign_keys=[lead_instructor_id])

    batches = db.relationship("Batch", back_populates="program", cascade="all, delete-orphan", order_by="Batch.start_date")

    def level_list(self):
        return [x.strip() for x in (self.levels or "").split(",") if x.strip()]

    def focus_list(self, lang):
        return [x.strip() for x in self.t("focus", lang).splitlines() if x.strip()]

    def open_batches(self):
        return [b for b in self.batches if b.status in ("open", "upcoming")]


class Batch(TimestampMixin, db.Model):
    __tablename__ = "batches"
    __table_args__ = (db.UniqueConstraint("program_id", "name", name="uq_batch_program_name"),)
    id = db.Column(db.Integer, primary_key=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    instructor_id = db.Column(db.Integer, db.ForeignKey("instructors.id"), index=True)
    capacity = db.Column(db.Integer, default=12, nullable=False)
    schedule_note = db.Column(db.String(200))
    meeting_url = db.Column(db.String(500))
    status = db.Column(db.String(20), default="upcoming", nullable=False, index=True)

    program = db.relationship("Program", back_populates="batches")
    instructor = db.relationship("Instructor")
    enrollments = db.relationship("Enrollment", back_populates="batch", cascade="all, delete-orphan")
    sessions = db.relationship("Session", back_populates="batch", cascade="all, delete-orphan", order_by="Session.starts_at")

    def active_count(self):
        return sum(1 for e in self.enrollments if e.status in ("pending", "active"))

    def seats_left(self):
        return max(self.capacity - self.active_count(), 0)

    def is_full(self):
        return self.seats_left() == 0


class Enrollment(TimestampMixin, db.Model):
    __tablename__ = "enrollments"
    __table_args__ = (db.UniqueConstraint("user_id", "batch_id", name="uq_enrollment_user_batch"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id"), nullable=False, index=True)
    status = db.Column(db.String(20), default="pending", nullable=False)

    user = db.relationship("User", backref=db.backref("enrollments", cascade="all, delete-orphan"))
    batch = db.relationship("Batch", back_populates="enrollments")
