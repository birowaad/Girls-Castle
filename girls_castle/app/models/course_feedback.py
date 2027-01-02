"""End-of-course feedback (app/feedback/) and the testimonials a student may offer for publishing.

Two separate things, kept apart on purpose:
    CourseFeedback / CourseFeedbackAnswer   her private answers. Read by the batch's trainer and the admins only.
    CourseReview                            a text she wrote for publishing, with its own consent. It has no link to
                                            her private answers and nothing is ever copied from them.
The questions themselves live in app/feedback/questions.py (the form is versioned there).
"""
from ..extensions import db
from .base import TimestampMixin, utcnow

REVIEW_STATES = ("pending", "approved", "rejected", "hidden", "archived")
REVIEW_NAMES = ("first", "alias", "none")
REVIEW_PLACES = ("course", "home", "social")     # where she agreed it may appear
GRANT_KINDS = ("early", "again")                 # early = before she finished the course; again = one more survey
                                                 # ("week" is a third kind, written only for a whole batch at once)


class CourseFeedback(TimestampMixin, db.Model):
    """One survey of one student about one batch. While status is "draft" the answers wait in `draft` (JSON) and
    nobody but her can see them; sending it writes them to CourseFeedbackAnswer and empties the draft."""
    __tablename__ = "course_feedback"
    __table_args__ = (db.UniqueConstraint("user_id", "batch_id", "attempt", name="uq_course_feedback_attempt"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_course_feedback_user"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_course_feedback_batch"), nullable=False, index=True)
    form = db.Column(db.String(10), nullable=False, default="end", server_default="end")   # questions.FORMS: end | week
    attempt = db.Column(db.Integer, nullable=False, default=1)      # counts both forms of this student and batch
    form_version = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(10), nullable=False, default="draft", index=True)      # draft | submitted
    draft = db.Column(db.Text)
    submitted_at = db.Column(db.DateTime)

    user = db.relationship("User")
    batch = db.relationship("Batch")
    answers = db.relationship("CourseFeedbackAnswer", back_populates="feedback", cascade="all, delete-orphan",
                              order_by="CourseFeedbackAnswer.id")


class CourseFeedbackAnswer(db.Model):
    """One answer. A question with several choices has one row per choice; the components question has one row per
    component (`option`) with its mark in `number`."""
    __tablename__ = "course_feedback_answers"
    __table_args__ = (db.UniqueConstraint("feedback_id", "question", "option", name="uq_course_feedback_answer"),)
    id = db.Column(db.Integer, primary_key=True)
    feedback_id = db.Column(db.Integer, db.ForeignKey("course_feedback.id", name="fk_course_feedback_answers_feedback",
                                                      ondelete="CASCADE"), nullable=False, index=True)
    question = db.Column(db.String(30), nullable=False, index=True)
    option = db.Column(db.String(30), nullable=False, default="")
    number = db.Column(db.Integer)
    text = db.Column(db.Text)

    feedback = db.relationship("CourseFeedback", back_populates="answers")


class CourseFeedbackGrant(TimestampMixin, db.Model):
    """An admin's written exception for one student: open the survey before she finished, or let her send it again."""
    __tablename__ = "course_feedback_grants"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_course_feedback_grants_user"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_course_feedback_grants_batch"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)
    reason = db.Column(db.String(300), nullable=False)
    granted_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_course_feedback_grants_by"))

    user = db.relationship("User", foreign_keys=[user_id])
    granted_by = db.relationship("User", foreign_keys=[granted_by_id])


class CourseFeedbackAlert(db.Model):
    """An alert the team was already told about, so each one is announced once per batch."""
    __tablename__ = "course_feedback_alerts"
    __table_args__ = (db.UniqueConstraint("batch_id", "code", name="uq_course_feedback_alert"),)
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_course_feedback_alerts_batch"), nullable=False, index=True)
    code = db.Column(db.String(60), nullable=False)       # e.g. "component:live", "problem:tech"
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class CourseReview(TimestampMixin, db.Model):
    """A testimonial she wrote for publishing. It shows only when an admin approved it AND her consent stands; the
    database itself refuses an approved row without consent."""
    __tablename__ = "course_reviews"
    __table_args__ = (
        db.UniqueConstraint("user_id", "batch_id", name="uq_course_review_user_batch"),
        db.CheckConstraint("status <> 'approved' OR (consent_at IS NOT NULL AND consent_withdrawn_at IS NULL)",
                           name="ck_course_review_consent"),
    )
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_course_reviews_user"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_course_reviews_batch"), nullable=False, index=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", name="fk_course_reviews_program"), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)              # her experience, in her own words: never edited by the team
    benefit = db.Column(db.Text)
    recommend = db.Column(db.Boolean)
    recommend_why = db.Column(db.Text)
    rating = db.Column(db.Integer)                         # 1-5, optional
    show_rating = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    name_mode = db.Column(db.String(10), nullable=False, default="none")
    alias = db.Column(db.String(40))
    use_photo = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    photo_version = db.Column(db.String(80))               # the very photo she agreed to; a later one is not shown
    places = db.Column(db.String(60), nullable=False, default="")     # comma separated REVIEW_PLACES
    consent_at = db.Column(db.DateTime)
    consent_text = db.Column(db.Text)                      # the sentence she agreed to, as it was shown
    consent_withdrawn_at = db.Column(db.DateTime)
    status = db.Column(db.String(10), nullable=False, default="pending", server_default="pending", index=True)
    excerpt = db.Column(db.Text)                           # shorter text chosen by the team; NULL = `body` as written
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_course_reviews_reviewer"))
    reviewed_at = db.Column(db.DateTime)

    user = db.relationship("User", foreign_keys=[user_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])
    batch = db.relationship("Batch")
    program = db.relationship("Program")
    log = db.relationship("CourseReviewLog", back_populates="review", cascade="all, delete-orphan",
                          order_by="CourseReviewLog.id")

    @property
    def place_list(self):
        return [p for p in (self.places or "").split(",") if p in REVIEW_PLACES]

    @property
    def consented(self):
        return self.consent_at is not None and self.consent_withdrawn_at is None and bool(self.place_list)

    @property
    def public_text(self):
        return (self.excerpt or self.body or "").strip()

    @property
    def public_name(self):
        """Her name the way she chose it, or None for "no name"."""
        if self.name_mode == "first":
            return self.user.first_name or None
        return (self.alias or None) if self.name_mode == "alias" else None

    @property
    def public_photo(self):
        """The photo may show: she agreed, under her own first name, and it is still the same photo."""
        pr = self.user.profile if self.user else None
        return bool(self.use_photo and self.name_mode == "first" and pr and pr.avatar_photo
                    and pr.avatar_photo == self.photo_version)


class CourseReviewLog(db.Model):
    """Everything that happened to a testimonial: who, when, and the text before and after an edit."""
    __tablename__ = "course_review_log"
    id = db.Column(db.Integer, primary_key=True)
    review_id = db.Column(db.Integer, db.ForeignKey("course_reviews.id", name="fk_course_review_log_review",
                                                    ondelete="CASCADE"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_course_review_log_actor"))
    action = db.Column(db.String(20), nullable=False)      # sent | approved | rejected | hidden | archived | edited | withdrawn
    before = db.Column(db.Text)
    after = db.Column(db.Text)
    note = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    review = db.relationship("CourseReview", back_populates="log")
    actor = db.relationship("User")
