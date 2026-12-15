from ..extensions import db
from .base import TimestampMixin, BilingualMixin

RESOURCE_CATEGORIES = [
    "vocabulary", "expressions", "grammar", "speaking", "listening",
    "reading", "writing", "worksheets", "presentations", "downloads",
]


class LearningResource(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "learning_resources"
    id = db.Column(db.Integer, primary_key=True)
    category = db.Column(db.String(30), nullable=False, index=True)
    title_en = db.Column(db.String(200), nullable=False)
    title_ar = db.Column(db.String(200), nullable=False)
    description_en = db.Column(db.Text)
    description_ar = db.Column(db.Text)
    file_path = db.Column(db.String(300))
    external_url = db.Column(db.String(500))
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), index=True)  # NULL = all members
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    program = db.relationship("Program")


class Notification(TimestampMixin, db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    message_key = db.Column(db.String(80), nullable=False)  # translation key
    params = db.Column(db.String(400))  # "k=v|k=v"
    link = db.Column(db.String(300))
    is_read = db.Column(db.Boolean, default=False, nullable=False, index=True)

    def param_dict(self):
        out = {}
        for part in (self.params or "").split("|"):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k] = v
        return out


class Achievement(BilingualMixin, db.Model):
    __tablename__ = "achievements"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False)
    name_en = db.Column(db.String(80), nullable=False)
    name_ar = db.Column(db.String(80), nullable=False)
    description_en = db.Column(db.String(200))
    description_ar = db.Column(db.String(200))


class MemberAchievement(TimestampMixin, db.Model):
    __tablename__ = "member_achievements"
    __table_args__ = (db.UniqueConstraint("user_id", "achievement_id", name="uq_member_achievement"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    achievement_id = db.Column(db.Integer, db.ForeignKey("achievements.id"), nullable=False)
    achievement = db.relationship("Achievement")


class ProgressRecord(TimestampMixin, db.Model):
    """One completed learning activity (activity, speaking practice, goal...)."""
    __tablename__ = "progress_records"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id"), index=True)
    kind = db.Column(db.String(30), nullable=False)  # activity | speaking | goal
    note = db.Column(db.String(300))


class Assignment(TimestampMixin, db.Model):
    __tablename__ = "assignments"
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    instructions = db.Column(db.Text)
    due_date = db.Column(db.Date)
    batch = db.relationship("Batch")


class Feedback(TimestampMixin, db.Model):
    """Structured instructor assessment (no automatic fluency scoring)."""
    __tablename__ = "feedback"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id"))
    fluency = db.Column(db.Integer)  # 1-5 rubric scores
    vocabulary = db.Column(db.Integer)
    confidence = db.Column(db.Integer)
    comment = db.Column(db.Text)
    author = db.relationship("User", foreign_keys=[author_id])


class Certificate(TimestampMixin, db.Model):
    """Certificate of completion. Issued by staff for a batch, or earned automatically by finishing a course.
    Anyone with the code can verify it at /certificate/<code>."""
    __tablename__ = "certificates"
    __table_args__ = (db.UniqueConstraint("user_id", "batch_id", name="uq_certificate"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id"))
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), index=True)
    code = db.Column(db.String(32), unique=True, nullable=False)
    name = db.Column(db.String(90))  # name printed on the certificate (defaults to the account name)
    level = db.Column(db.String(8))
    lessons_done = db.Column(db.Integer)
    revoked = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    issued_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))  # empty = earned automatically
    signer_id = db.Column(db.Integer, db.ForeignKey("instructors.id", name="fk_certificates_signer"))  # trainer who signs
    signer = db.relationship("Instructor")
    batch = db.relationship("Batch")
    program = db.relationship("Program")
    user = db.relationship("User", foreign_keys=[user_id])
    issued_by = db.relationship("User", foreign_keys=[issued_by_id])

    @property
    def the_program(self):
        return self.program or (self.batch.program if self.batch else None)

    @property
    def display_name(self):
        return self.name or self.user.full_name.replace("(sample)", "").strip()
