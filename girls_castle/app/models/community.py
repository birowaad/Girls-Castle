from ..extensions import db
from .base import TimestampMixin, BilingualMixin

TOPIC_CATEGORIES = [
    "personal_development", "relationships", "modern_motherhood", "self_awareness",
    "emotional_intelligence", "social_intelligence", "lifestyle", "culture_society", "speaking_practice",
    "psychology", "career",
]
REACTIONS = ["heart", "clap", "idea"]


class DiscussionTopic(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "discussion_topics"
    id = db.Column(db.Integer, primary_key=True)
    category = db.Column(db.String(40), nullable=False, index=True)
    title_en = db.Column(db.String(200), nullable=False)
    title_ar = db.Column(db.String(200), nullable=False)
    prompt_en = db.Column(db.Text)
    prompt_ar = db.Column(db.Text)
    kind = db.Column(db.String(20), default="topic", nullable=False)  # topic | challenge | announcement
    is_published = db.Column(db.Boolean, default=True, nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    posts = db.relationship("Post", back_populates="topic", cascade="all, delete-orphan", order_by="Post.created_at.desc()")


class Post(TimestampMixin, db.Model):
    __tablename__ = "posts"
    id = db.Column(db.Integer, primary_key=True)
    topic_id = db.Column(db.Integer, db.ForeignKey("discussion_topics.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    is_hidden = db.Column(db.Boolean, default=False, nullable=False)

    topic = db.relationship("DiscussionTopic", back_populates="posts")
    author = db.relationship("User")
    comments = db.relationship("Comment", back_populates="post", cascade="all, delete-orphan", order_by="Comment.created_at")
    reactions = db.relationship("Reaction", back_populates="post", cascade="all, delete-orphan")

    def reaction_counts(self):
        counts = {r: 0 for r in REACTIONS}
        for r in self.reactions:
            counts[r.kind] = counts.get(r.kind, 0) + 1
        return counts


class Comment(TimestampMixin, db.Model):
    __tablename__ = "comments"
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.Text, nullable=False)
    is_hidden = db.Column(db.Boolean, default=False, nullable=False)

    post = db.relationship("Post", back_populates="comments")
    author = db.relationship("User")


class Reaction(TimestampMixin, db.Model):
    __tablename__ = "reactions"
    __table_args__ = (db.UniqueConstraint("post_id", "user_id", "kind", name="uq_reaction"),)
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    kind = db.Column(db.String(12), nullable=False)

    post = db.relationship("Post", back_populates="reactions")


class Report(TimestampMixin, db.Model):
    """Moderation report on a post, a comment or a message in a course circle."""
    __tablename__ = "reports"
    id = db.Column(db.Integer, primary_key=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id"))
    comment_id = db.Column(db.Integer, db.ForeignKey("comments.id"))
    circle_post_id = db.Column(db.Integer, db.ForeignKey("circle_posts.id", name="fk_reports_circle_post", ondelete="CASCADE"))
    reason = db.Column(db.String(300), nullable=False)
    resolved = db.Column(db.Boolean, default=False, nullable=False, index=True)

    reporter = db.relationship("User")
    post = db.relationship("Post")
    comment = db.relationship("Comment")
    circle_post = db.relationship("CirclePost")

    @property
    def target(self):
        """The reported message (each has body and is_hidden)."""
        return self.comment or self.circle_post or self.post
