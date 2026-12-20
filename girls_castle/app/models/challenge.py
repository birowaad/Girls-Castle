"""Weekly and monthly challenges in the learning center (pronunciation, shadowing, grammar, vocabulary).

A challenge is led by a trainer and runs for a week or a month. It can carry:
- a lesson video, as a YouTube link only (embedded from the platform's channel, nothing stored on our server),
- a task members answer with a short text and/or a link (a voice note or video on Drive, Telegram, YouTube...),
- a live practice room the trainer opens from the challenge (rooms can already be split into breakout rooms).
"""
import re
from datetime import date

from ..extensions import db
from .base import TimestampMixin, BilingualMixin, utcnow

CHALLENGE_SKILLS = ["pronunciation", "shadowing", "grammar", "vocabulary"]
CHALLENGE_PERIODS = ["weekly", "monthly"]
ENTRY_STATUSES = ["joined", "done", "reviewed"]
# Practice time a finished challenge adds to her hours when the trainer leaves "minutes" empty
# (watching the lesson + practising + sending the task). A live room inside a challenge is counted
# separately, by the real voice time, like every other room.
DEFAULT_MINUTES = {"weekly": 30, "monthly": 90}

_YT = re.compile(r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})")


def youtube_id(url):
    """The 11-character video id of a YouTube link, or None for anything that is not YouTube."""
    m = _YT.search(url or "")
    return m.group(1) if m else None


class Challenge(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "challenges"
    id = db.Column(db.Integer, primary_key=True)
    skill = db.Column(db.String(16), nullable=False, index=True)
    period = db.Column(db.String(10), nullable=False, default="weekly")
    level = db.Column(db.String(8))          # one of LEVELS; NULL = every level
    title_en = db.Column(db.String(200), nullable=False)
    title_ar = db.Column(db.String(200), nullable=False)
    description_en = db.Column(db.Text)      # what the challenge is about / how to practise
    description_ar = db.Column(db.Text)
    task_en = db.Column(db.Text)             # what to send in (optional: no task = just watch / attend)
    task_ar = db.Column(db.Text)
    video_url = db.Column(db.String(500))    # YouTube only
    starts_on = db.Column(db.Date, nullable=False, index=True)
    ends_on = db.Column(db.Date, nullable=False, index=True)
    trainer_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_challenges_trainer", ondelete="SET NULL"))
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_challenges_room", ondelete="SET NULL"))
    is_published = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    minutes = db.Column(db.Integer)          # practice time it adds to her hours once finished; NULL = DEFAULT_MINUTES
    # Practice with the speaking coach inside this challenge, limited to this many minutes (set by the admin / trainer
    # per challenge). NULL = no coach practice in this challenge. When her time is up the conversation is sent to the
    # trainer at once and the challenge counts as finished.
    coach_minutes = db.Column(db.Integer)
    # A picture shown during the challenge and above the coach conversation (e.g. "describe this picture"). Stored
    # with uploads.save_upload, already made small for slow networks; NULL = none.
    image_key = db.Column(db.String(120))
    # NULL = a free challenge in Tower 2 (Way to Speak) for every member. Set to a paid programme = a Tower 1
    # challenge, open only to students whose payment for that programme is confirmed (e.g. a future paid track for
    # the castle's collaborators). Switched per challenge in the admin form, no code change needed.
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", name="fk_challenges_program", ondelete="SET NULL"),
                           index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_challenges_creator", ondelete="SET NULL"))
    trainer = db.relationship("User", foreign_keys=[trainer_id])
    room = db.relationship("PracticeRoom")
    program = db.relationship("Program")
    entries = db.relationship("ChallengeEntry", back_populates="challenge", cascade="all, delete-orphan",
                              order_by="ChallengeEntry.updated_at.desc()")

    def youtube_id(self):
        return youtube_id(self.video_url)

    def practice_minutes(self):
        """Minutes added to a member's practice hours when she finishes this challenge (a coach challenge without a
        fixed number counts her real coach time instead; see ChallengeEntry.practice_minutes)."""
        return self.minutes or self.coach_minutes or DEFAULT_MINUTES.get(self.period, 30)

    def state(self, today=None):
        today = today or date.today()
        if today < self.starts_on:
            return "soon"
        return "ended" if today > self.ends_on else "running"

    def days_left(self, today=None):
        return max(0, (self.ends_on - (today or date.today())).days)

    def live_room(self):
        r = self.room
        if r and r.is_open and (r.ends_at is None or r.ends_at > utcnow()):
            return r
        return None

    def count(self, *statuses):
        return sum(1 for e in self.entries if not statuses or e.status in statuses)


class ChallengeEntry(TimestampMixin, db.Model):
    """One member taking part in a challenge: joined -> done (sent her task) -> reviewed by the trainer."""
    __tablename__ = "challenge_entries"
    __table_args__ = (db.UniqueConstraint("challenge_id", "user_id", name="uq_challenge_entry"),)
    id = db.Column(db.Integer, primary_key=True)
    challenge_id = db.Column(db.Integer, db.ForeignKey("challenges.id", name="fk_challenge_entries_challenge", ondelete="CASCADE"),
                             nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_challenge_entries_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    status = db.Column(db.String(10), nullable=False, default="joined")
    answer = db.Column(db.Text)
    link = db.Column(db.String(500))
    done_at = db.Column(db.DateTime)
    feedback = db.Column(db.Text)
    reviewed_at = db.Column(db.DateTime)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_challenge_entries_reviewer", ondelete="SET NULL"))
    # Practice with the speaking coach (challenges with coach_minutes): when she started, the seconds counted once it
    # ended (NULL while running / never started), and the conversation that was sent to the trainer.
    coach_started_at = db.Column(db.DateTime)
    coach_seconds = db.Column(db.Integer)
    coach_transcript = db.Column(db.Text)
    # The coach goal (Challenge.coach_minutes) only marks the achievement; she may keep talking afterwards. The session
    # ends when she presses "End" (or leaves it idle); until then coach_closed_at is NULL.
    coach_closed_at = db.Column(db.DateTime)
    challenge = db.relationship("Challenge", back_populates="entries")
    user = db.relationship("User", foreign_keys=[user_id])
    reviewer = db.relationship("User", foreign_keys=[reviewed_by_id])

    @property
    def finished(self):
        return self.status in ("done", "reviewed")

    @property
    def coach_running(self):
        return self.coach_started_at is not None and self.coach_closed_at is None

    @property
    def coach_achieved(self):
        """She reached the coach goal (or ended early with at least one answer): the challenge counts as done."""
        return self.coach_seconds is not None

    def practice_minutes(self):
        """Minutes this finished challenge adds to her practice hours: the trainer's fixed number when set, otherwise
        her real time with the coach (coach challenges), otherwise the default for the period."""
        c = self.challenge
        if not c.minutes and self.coach_seconds:
            return max(1, int(round(self.coach_seconds / 60)))
        return c.practice_minutes()
