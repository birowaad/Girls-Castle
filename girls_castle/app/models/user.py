from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from ..extensions import db, login_manager
from .base import TimestampMixin

# Role names, highest privilege first.
SUPER_ADMIN, ADMIN, TRAINER, MEMBER = "super_admin", "admin", "trainer", "member"
ROLE_NAMES = [SUPER_ADMIN, ADMIN, TRAINER, MEMBER]
LEVELS = ["A1-A2", "B1-B2", "B2-C1"]


class Role(db.Model):
    __tablename__ = "roles"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(32), unique=True, nullable=False)


class User(UserMixin, TimestampMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False, index=True)
    is_active_account = db.Column(db.Boolean, default=True, nullable=False)
    preferred_language = db.Column(db.String(2), default="en", nullable=False)
    last_login_at = db.Column(db.DateTime)
    # Membership: new accounts get a 7-day trial; admins activate paid plans (payment is handled outside the app for now).
    membership_status = db.Column(db.String(12), default="trial", nullable=False, server_default="trial")  # trial | active | expired
    membership_plan = db.Column(db.String(20))
    membership_until = db.Column(db.DateTime)
    trial_ends_at = db.Column(db.DateTime)

    role = db.relationship("Role")
    profile = db.relationship("MemberProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self):  # used by Flask-Login to refuse deactivated accounts
        return self.is_active_account

    def has_role(self, *names):
        return self.role is not None and self.role.name in names

    @property
    def is_staff(self):
        return self.has_role(SUPER_ADMIN, ADMIN)

    TRIAL_DAYS = 7

    def access(self):
        """Return (kind, days_left): staff | member | trial | guest. Checked on the server for every gated route."""
        from datetime import timedelta
        from .base import utcnow
        if self.has_role(SUPER_ADMIN, ADMIN, TRAINER):
            return "staff", None
        now = utcnow()
        if self.membership_status == "active" and (self.membership_until is None or self.membership_until > now):
            left = (self.membership_until - now).days if self.membership_until else None
            return "member", left
        ends = self.trial_ends_at or ((self.created_at or now) + timedelta(days=self.TRIAL_DAYS))
        if self.membership_status == "trial" and ends > now:
            return "trial", max((ends - now).days, 0) + (1 if (ends - now).seconds else 0)
        return "guest", 0

    @property
    def has_full_access(self):
        return self.access()[0] in ("staff", "member", "trial")

    @property
    def first_name(self):
        return (self.full_name or "").split(" ")[0]


class MemberProfile(TimestampMixin, db.Model):
    __tablename__ = "member_profiles"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    country = db.Column(db.String(80))
    english_level = db.Column(db.String(8), default="A1-A2")
    learning_goals = db.Column(db.Text)
    program_interest_id = db.Column(db.Integer, db.ForeignKey("programs.id"))
    telegram_username = db.Column(db.String(64))
    bio = db.Column(db.Text)
    weekly_goal_sessions = db.Column(db.Integer, default=2)
    accepted_guidelines = db.Column(db.Boolean, default=False, nullable=False)

    user = db.relationship("User", back_populates="profile")
    program_interest = db.relationship("Program")


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))
