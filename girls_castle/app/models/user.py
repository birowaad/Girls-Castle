from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from ..extensions import db, login_manager
from .base import TimestampMixin, utcnow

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
    google_sub = db.Column(db.String(64), unique=True, index=True)   # Google account id, when she signs in with Google
    full_name = db.Column(db.String(120), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False, index=True)
    is_active_account = db.Column(db.Boolean, default=True, nullable=False)
    preferred_language = db.Column(db.String(2), default="en", nullable=False)
    last_login_at = db.Column(db.DateTime)
    last_seen_at = db.Column(db.DateTime, index=True)   # last page she opened (updated at most every 30 min)
    # Membership: new accounts get a 7-day trial; admins activate paid plans (payment is handled outside the app for now).
    membership_status = db.Column(db.String(12), default="trial", nullable=False, server_default="trial")  # trial | active | expired
    membership_plan = db.Column(db.String(20))
    membership_until = db.Column(db.DateTime)
    hall_seen_at = db.Column(db.DateTime)   # last time she opened the castle community, for the number in the menu
    trial_ends_at = db.Column(db.DateTime)
    # Founding member (launch offer): her share link /r/<ref_code> opened by enough different people unlocks
    # full access for a while (app/founding.py offer_days); founding_at stays for good (badge, lifelong discount, line on certificates).
    ref_code = db.Column(db.String(12), unique=True, index=True)
    founding_at = db.Column(db.DateTime)
    founding_until = db.Column(db.DateTime)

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
        if self.founding_until and self.founding_until > now:
            return "member", (self.founding_until - now).days
        ends = self.trial_ends_at or ((self.created_at or now) + timedelta(days=self.TRIAL_DAYS))
        if self.membership_status == "trial" and ends > now:
            return "trial", max((ends - now).days, 0) + (1 if (ends - now).seconds else 0)
        return "guest", 0

    @property
    def is_founding(self):
        """Became a founding member (kept for good, even after the free months end)."""
        return self.founding_at is not None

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
    # app/leads.py: where she came from (telegram, facebook, friend...), and when she asked to hear about the next batch
    signup_source = db.Column(db.String(24))
    course_interest_at = db.Column(db.DateTime)
    lead_contacted_at = db.Column(db.DateTime)      # the team wrote to her about the course (Admin > Members > Leads)
    telegram_username = db.Column(db.String(64))
    bio = db.Column(db.Text)
    occupation = db.Column(db.String(80))   # e.g. "university student", "nurse"
    city = db.Column(db.String(80))
    open_to_partners = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())  # happy to practise with other members
    weekly_goal_sessions = db.Column(db.Integer, default=2)
    accepted_guidelines = db.Column(db.Boolean, default=False, nullable=False)
    # Profile picture: "preset:N" (one of the built-in feminine avatars) or "photo:<version>" (UserAvatar row).
    avatar = db.Column(db.String(80))
    # Telegram reminder bot: chat id after she links her account; one-time token used in the bot link.
    telegram_chat_id = db.Column(db.String(32), index=True)
    telegram_link_token = db.Column(db.String(40), index=True)
    telegram_reminders = db.Column(db.Boolean, default=True, nullable=False, server_default=db.true())
    # daily course task messages from the bot (app/telegram/task_nudges.py); session reminders are not affected
    task_reminders = db.Column(db.Boolean, default=True, nullable=False, server_default=db.true())
    streak_reminders = db.Column(db.Boolean, default=True, nullable=False, server_default=db.true())  # flame and friends' messages
    # her time zone in minutes east of UTC, as her browser last reported it (NULL = not known yet)
    tz_offset = db.Column(db.Integer)
    # warm "we miss you" emails when she has been away from the platform (she can stop them from any email)
    email_reminders = db.Column(db.Boolean, default=True, nullable=False, server_default=db.true())
    # Accessibility mode for blind and low-vision members: larger text, high contrast, no motion, read-aloud.
    a11y_mode = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    # "dark" or "light" once she used the moon/sun switch; NULL = follow her device
    theme = db.Column(db.String(5))
    # Weekly practice goal in minutes (voice rooms, live sessions and events) and her current member title.
    weekly_goal_minutes = db.Column(db.Integer, default=60, nullable=False, server_default="60")
    # When she closed the Tower 2 "how studying works here" card (NULL = show it on her first visit)
    t2_intro_seen_at = db.Column(db.DateTime)
    rank = db.Column(db.String(20))
    # her name may appear on the wall of honour and the monthly ranking (she can turn this off)
    show_on_honor = db.Column(db.Boolean, default=True, nullable=False, server_default=db.true())
    # her classmates may see how many course tasks she has finished (app/courses/classmates.py); off until she chooses it
    show_progress = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())

    user = db.relationship("User", back_populates="profile")

    @property
    def avatar_preset(self):
        if self.avatar and self.avatar.startswith("preset:"):
            try:
                return int(self.avatar.split(":", 1)[1])
            except ValueError:
                return None
        return None

    @property
    def avatar_photo(self):
        """Version string of the uploaded photo (used to refresh cached images), or None."""
        return self.avatar.split(":", 1)[1] if self.avatar and self.avatar.startswith("photo:") else None

    program_interest = db.relationship("Program")


class UserAvatar(db.Model):
    """The uploaded profile photo, resized to 256x256 and kept in the database so it survives redeploys."""
    __tablename__ = "user_avatars"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    data = db.Column(db.LargeBinary, nullable=False)
    mime = db.Column(db.String(20), default="image/webp", nullable=False)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class ReferralVisit(db.Model):
    """One person who opened a member's share link. Only a salted hash of the visitor's network address is kept
    (never the address itself), so the same person counts once."""
    __tablename__ = "referral_visits"
    __table_args__ = (db.UniqueConstraint("referrer_id", "visitor_hash", name="uq_referral_visit"),)
    id = db.Column(db.Integer, primary_key=True)
    referrer_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_referral_visits_user", ondelete="CASCADE"),
                            nullable=False, index=True)
    visitor_hash = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Friendship(db.Model):
    """A friend request between two members; accepted requests make them friends."""
    __tablename__ = "friendships"
    __table_args__ = (db.UniqueConstraint("requester_id", "addressee_id", name="uq_friendship"),)
    id = db.Column(db.Integer, primary_key=True)
    requester_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    addressee_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    status = db.Column(db.String(10), default="pending", nullable=False)  # pending | accepted
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    requester = db.relationship("User", foreign_keys=[requester_id])
    addressee = db.relationship("User", foreign_keys=[addressee_id])

    @staticmethod
    def between(a, b):
        return Friendship.query.filter(
            ((Friendship.requester_id == a) & (Friendship.addressee_id == b))
            | ((Friendship.requester_id == b) & (Friendship.addressee_id == a))).first()

    @staticmethod
    def friend_ids(uid):
        rows = Friendship.query.filter(((Friendship.requester_id == uid) | (Friendship.addressee_id == uid))
                                       & (Friendship.status == "accepted")).all()
        return [r.addressee_id if r.requester_id == uid else r.requester_id for r in rows]
