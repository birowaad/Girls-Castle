"""Her streaks (app/streak.py): the days she opened the castle, the days she won back with points, and what she has
already been congratulated for."""
from .base import db, utcnow

DAY_KINDS = ["visit", "visit_fix", "task_fix"]


class MemberDay(db.Model):
    """One platform day (Riyadh) of one member. kind: "visit" = she opened the castle that day; "visit_fix" / "task_fix" =
    a missed day she won back with castle points: it joins the days before and after it without counting itself.
    Days with a finished course task are not stored: they are read from the finished tasks."""
    __tablename__ = "member_days"
    __table_args__ = (db.UniqueConstraint("user_id", "day", "kind", name="uq_member_day"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_member_days_user", ondelete="CASCADE"), nullable=False)
    day = db.Column(db.Date, nullable=False)
    kind = db.Column(db.String(12), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class MemberStreak(db.Model):
    """Her longest streaks, and the last milestone celebrated in the streak that is running now (0 = none yet)."""
    __tablename__ = "member_streaks"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_member_streaks_user", ondelete="CASCADE"),
                        primary_key=True, autoincrement=False)
    visit_best = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    task_best = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    visit_cheered = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    task_cheered = db.Column(db.Integer, nullable=False, default=0, server_default="0")


DUO_LENGTHS = (7, 14, 21)
DUO_STATUSES = ("pending", "active", "declined", "left")
NOTE_KINDS = ("invite", "accept", "cheer", "dare", "done")


class StreakDuo(db.Model):
    """Two friends keep their streak together for `days` days (app/duo.py). It starts the day the friend accepts."""
    __tablename__ = "streak_duos"
    id = db.Column(db.Integer, primary_key=True)
    inviter_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_streak_duos_inviter", ondelete="CASCADE"),
                           nullable=False, index=True)
    friend_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_streak_duos_friend", ondelete="CASCADE"),
                          nullable=False, index=True)
    days = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="pending", server_default="pending")
    starts_on = db.Column(db.Date)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    inviter = db.relationship("User", foreign_keys=[inviter_id])
    friend = db.relationship("User", foreign_keys=[friend_id])


class StreakNote(db.Model):
    """What one friend sent the other: the invitation, a ready-made cheer, a small challenge (dare)... Never free text.
    One of each kind a day; told: her friend's Telegram message was sent, or is not wanted."""
    __tablename__ = "streak_notes"
    __table_args__ = (db.UniqueConstraint("duo_id", "author_id", "kind", "day", name="uq_streak_note"),)
    id = db.Column(db.Integer, primary_key=True)
    duo_id = db.Column(db.Integer, db.ForeignKey("streak_duos.id", name="fk_streak_notes_duo", ondelete="CASCADE"), nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_streak_notes_author", ondelete="CASCADE"), nullable=False)
    to_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_streak_notes_to", ondelete="CASCADE"), nullable=False)
    kind = db.Column(db.String(10), nullable=False)
    code = db.Column(db.String(12))
    day = db.Column(db.Date, nullable=False)
    done_at = db.Column(db.DateTime)          # a dare: when she did it
    told = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false(), index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    author = db.relationship("User", foreign_keys=[author_id])
    to = db.relationship("User", foreign_keys=[to_id])
    duo = db.relationship("StreakDuo")
