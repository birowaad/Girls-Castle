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
