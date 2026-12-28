"""The trainer's presence: her reactions to finished tasks, and the small community of each course batch."""
from ..extensions import db
from .base import TimestampMixin

CHEER_KINDS = {"heart": "❤️", "clap": "👏", "star": "🌟", "strong": "💪"}


class TaskCheer(TimestampMixin, db.Model):
    """One trainer's reaction and / or short comment on one task a member finished (a lesson or a challenge).
    One row per trainer and task; the row goes when she takes back both."""
    __tablename__ = "task_cheers"
    __table_args__ = (db.UniqueConstraint("author_id", "progress_id", name="uq_task_cheer_progress"),
                      db.UniqueConstraint("author_id", "entry_id", name="uq_task_cheer_entry"))
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_task_cheers_user", ondelete="CASCADE"),
                        nullable=False, index=True)          # the student
    author_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_task_cheers_author", ondelete="CASCADE"),
                          nullable=False)
    progress_id = db.Column(db.Integer, db.ForeignKey("lesson_progress.id", name="fk_task_cheers_progress",
                                                      ondelete="CASCADE"), index=True)
    entry_id = db.Column(db.Integer, db.ForeignKey("challenge_entries.id", name="fk_task_cheers_entry",
                                                   ondelete="CASCADE"), index=True)
    kind = db.Column(db.String(10))
    note = db.Column(db.String(300))

    author = db.relationship("User", foreign_keys=[author_id])
    progress = db.relationship("LessonProgress")
    entry = db.relationship("ChallengeEntry")

    @property
    def emoji(self):
        return CHEER_KINDS.get(self.kind, "💬")


class CirclePost(TimestampMixin, db.Model):
    """A message in a batch's course circle (app/courses/circle.py); parent_id set = a reply to that message."""
    __tablename__ = "circle_posts"
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_circle_posts_batch", ondelete="CASCADE"),
                         nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_circle_posts_author", ondelete="CASCADE"),
                          nullable=False, index=True)
    parent_id = db.Column(db.Integer, db.ForeignKey("circle_posts.id", name="fk_circle_posts_parent", ondelete="CASCADE"),
                          index=True)
    body = db.Column(db.Text, nullable=False)
    is_pinned = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    is_hidden = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())   # after a report
    # Made by the form, so a message sent again after a cut connection is not posted twice.
    nonce = db.Column(db.String(32), unique=True)

    batch = db.relationship("Batch")
    author = db.relationship("User")
    replies = db.relationship("CirclePost", cascade="all, delete-orphan", order_by="CirclePost.id")
    reactions = db.relationship("CircleReaction", cascade="all, delete-orphan")


class CircleReaction(TimestampMixin, db.Model):
    """One reaction per person and message; choosing another one replaces it."""
    __tablename__ = "circle_reactions"
    __table_args__ = (db.UniqueConstraint("post_id", "user_id", name="uq_circle_reaction"),)
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("circle_posts.id", name="fk_circle_reactions_post", ondelete="CASCADE"),
                        nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_circle_reactions_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)

    user = db.relationship("User")


class CircleSeen(db.Model):
    """When she last opened her batch's circle, for the "new messages" number."""
    __tablename__ = "circle_seen"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_circle_seen_user", ondelete="CASCADE"),
                        primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_circle_seen_batch", ondelete="CASCADE"),
                         primary_key=True)
    seen_at = db.Column(db.DateTime, nullable=False)
