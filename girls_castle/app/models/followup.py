"""Absence follow-up: one row per warm message (Telegram and / or email) sent to a member who has been away."""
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
    email_ok = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    sent_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    user = db.relationship("User")


class TaskNudge(db.Model):
    """A daily-task message on Telegram (kind new | evening | done | help), a task already announced (kind "task"),
    "your partner is waiting" for the partner call (kind "partner"), or a message about her streak or from a friend
    (kinds "streak" and "friend", app/telegram/streak_nudges.py), or a new member's day 1 / 3 / 7 / 21 message (kind "signup", key = the day),
    or the messages around the level test and her answer to them (kinds "level" and "goal", app/telegram/level_plan.py).
    `key` is what must not repeat (a day, or lesson:opening day); the unique key also stops a second worker."""
    __tablename__ = "task_nudges"
    __table_args__ = (db.UniqueConstraint("user_id", "kind", "key", name="uq_task_nudge"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_task_nudges_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, index=True)      # her local day, for the daily limit
    kind = db.Column(db.String(10), nullable=False)
    key = db.Column(db.String(32), nullable=False)
    telegram_ok = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    sent_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class TaskHelpRequest(db.Model):
    """Her tasks piled up and she asked for help from the bot. reason: tasks (needs explaining) | time (lighter plan)."""
    __tablename__ = "task_help_requests"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_task_help_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_task_help_batch", ondelete="CASCADE"),
                         nullable=False, index=True)
    reason = db.Column(db.String(10), nullable=False)
    waiting = db.Column(db.Integer, nullable=False, default=0, server_default="0")   # unfinished tasks when she asked
    status = db.Column(db.String(10), nullable=False, default="open", server_default="open", index=True)  # open | done
    handled_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_task_help_handled_by", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    done_at = db.Column(db.DateTime)

    user = db.relationship("User", foreign_keys=[user_id])
    batch = db.relationship("Batch")


SKILL_REQUEST_SKILLS = ("grammar", "pronunciation")
SKILL_REQUEST_STATUSES = ("open", "planned", "done")


class SkillRequest(db.Model):
    """Tower 1 clinic: a course student flags a grammar or pronunciation problem; a specialist trainer answers it
    in a short clinic session of her batch (status "planned", session_id set) or with a written note ("done")."""
    __tablename__ = "skill_requests"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_skill_requests_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_skill_requests_batch", ondelete="SET NULL"),
                         index=True)
    skill = db.Column(db.String(16), nullable=False)
    body = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="open", server_default="open", index=True)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", name="fk_skill_requests_session",
                                                     ondelete="SET NULL"), index=True)
    trainer_note = db.Column(db.Text)
    handled_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_skill_requests_handled_by"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    done_at = db.Column(db.DateTime)

    user = db.relationship("User", foreign_keys=[user_id])
    handled_by = db.relationship("User", foreign_keys=[handled_by_id])
    batch = db.relationship("Batch")
    session = db.relationship("Session")

    def age_days(self, now=None):
        return ((now or utcnow()) - self.created_at).days
