from sqlalchemy.orm import deferred

from ..extensions import db
from .base import TimestampMixin, BilingualMixin

BATCH_STATUSES = ["upcoming", "open", "running", "completed", "cancelled"]
ENROLLMENT_STATUSES = ["pending", "active", "completed", "withdrawn"]
# Tower 1 (paid courses): a seat is "active" once the team has confirmed her payment. Only then (or after the
# course, "completed") can she open the course, its lessons, files and the live-session link. "pending" = she
# asked for a seat and the payment is not confirmed yet.
PAID_ENROLLMENT = ("active", "completed")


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
    # The course's weekly template as JSON (app/courses/week_plan.py); NULL = the default week.
    week_plan = db.Column(db.Text)
    is_published = db.Column(db.Boolean, default=True, nullable=False)
    sort_order = db.Column(db.Integer, default=0)
    # the trainer who signs certificates earned by finishing the course online
    lead_instructor_id = db.Column(db.Integer, db.ForeignKey("instructors.id", name="fk_programs_lead_instructor"))
    lead_instructor = db.relationship("Instructor", foreign_keys=[lead_instructor_id])
    # where members ask the trainer about content / payment (Telegram, WhatsApp...); empty = the site's teacher contact (app/contact.py)
    contact_url = db.Column(db.String(500))
    # Which tower the course lives in: 1 = paid course with batches (opens after payment), 2 = free self-paced course
    # in Tower 2 (Way to Speak, e.g. Miss.Ibtihal's Phonetics and Shadowing): open to every member, no seat needed.
    tower = db.Column(db.Integer, default=1, server_default="1", nullable=False)

    batches = db.relationship("Batch", back_populates="program", cascade="all, delete-orphan", order_by="Batch.start_date")

    def contact_link(self):
        """Her trainer's link as a working https address, whatever the admin typed ('@name', 't.me/name', a full link).
        Something that can't be a link falls back to the site's teacher contact instead of a dead button."""
        from ..contact import normalize, trainer_contact_url
        raw = (self.contact_url or "").strip()
        bare = raw.split("://", 1)[-1].lstrip("/")      # 'https://@name' is a handle too
        return normalize(bare if bare.startswith("@") else raw) or normalize("https://" + bare) or trainer_contact_url()

    def level_list(self):
        return [x.strip() for x in (self.levels or "").split(",") if x.strip()]

    def focus_list(self, lang):
        return [x.strip() for x in self.t("focus", lang).splitlines() if x.strip()]

    @property
    def is_free(self):
        return self.tower == 2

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
    # seats already booked outside the platform (WhatsApp, bank transfer, earlier lists...)
    reserved_seats = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    # Full price of a seat in US dollars; empty = the price is not shown on the platform (it is agreed with the team).
    price = db.Column(db.Numeric(8, 2))
    # The offer on this batch: % off every seat asked for while it is on. 0 = no offer.
    discount_percent = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    schedule_note = db.Column(db.String(200))
    meeting_url = db.Column(db.String(500))
    status = db.Column(db.String(20), default="upcoming", nullable=False, index=True)

    program = db.relationship("Program", back_populates="batches")
    instructor = db.relationship("Instructor")
    enrollments = db.relationship("Enrollment", back_populates="batch", cascade="all, delete-orphan")
    sessions = db.relationship("Session", back_populates="batch", cascade="all, delete-orphan", order_by="Session.starts_at")

    def active_count(self):
        return sum(1 for e in self.enrollments if e.status in ("pending", "active"))

    def taken_count(self):
        """Seats taken: platform enrolments (pending/active) plus seats reserved outside the platform."""
        return self.active_count() + (self.reserved_seats or 0)

    def seats_left(self):
        return max((self.capacity or 0) - self.taken_count(), 0)

    def is_full(self):
        return self.seats_left() == 0

    def price_after(self, percent):
        """The seat's price after this % off, or None when the batch has no price."""
        return None if self.price is None else self.price * (100 - (percent or 0)) / 100

    def give_offer(self, enrollment):
        """Put the batch's current offer on a seat that is not paid yet. A better offer she already has stays: ending
        or lowering the offer never raises the price of a seat already asked for."""
        enrollment.discount_percent = max(enrollment.discount_percent or 0, self.discount_percent or 0)

    def few_seats_left(self, threshold=3):
        return 0 < self.seats_left() <= threshold

    @property
    def remaining_seats(self):
        """What the admin types in the batch form ("seats left right now"); stored as reserved_seats."""
        if self.capacity is None:
            return None
        return self.seats_left()

    @remaining_seats.setter
    def remaining_seats(self, value):
        if value is None or self.capacity is None:
            return
        self.reserved_seats = max(self.capacity - self.active_count() - value, 0)


class Enrollment(TimestampMixin, db.Model):
    __tablename__ = "enrollments"
    __table_args__ = (db.UniqueConstraint("user_id", "batch_id", name="uq_enrollment_user_batch"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id"), nullable=False, index=True)
    status = db.Column(db.String(20), default="pending", nullable=False)
    # Left out of the daily partner calls (app/courses/partners.py): NULL = by herself (the team is, students are not),
    # True / False = what the trainer chose on the pairs page.
    no_partner = db.Column(db.Boolean)
    # The batch's offer when she asked for the seat (Batch.give_offer), kept when the offer ends. 0 = full price.
    discount_percent = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    # She agreed that every member may see her first name and her points of this course (app/honor_groups.py)
    show_points = db.Column(db.Boolean, default=False, server_default=db.false(), nullable=False)
    # ... and her practice hours in it. Apart, because the first students agreed when only points were shown.
    show_hours = db.Column(db.Boolean, default=False, server_default=db.false(), nullable=False)

    user = db.relationship("User", backref=db.backref("enrollments", cascade="all, delete-orphan"))
    batch = db.relationship("Batch", back_populates="enrollments")

    @property
    def paid(self):
        """Payment confirmed by the team: the course and its resources are open to her."""
        return self.status in PAID_ENROLLMENT


class CourseJoin(TimestampMixin, db.Model):
    """She pressed "Start this course" on a free Tower 2 course. Free courses have no seats or payment, so this is
    how the platform knows which free courses are hers: only those show in her learning center, and the trainer's
    daily board lists the members who joined."""
    __tablename__ = "course_joins"
    __table_args__ = (db.UniqueConstraint("user_id", "program_id", name="uq_course_join_user_program"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", ondelete="CASCADE"), nullable=False, index=True)

    user = db.relationship("User", backref=db.backref("course_joins", cascade="all, delete-orphan"))
    program = db.relationship("Program", backref=db.backref("joins", cascade="all, delete-orphan"))
