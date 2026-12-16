from .base import db, utcnow


class TeamGroup(db.Model):
    """A Telegram group the platform bot has seen a message in (the bot must be an admin to see them).
    Staff pick one as the team's working group; the bot then creates its topics and posts alerts there."""
    __tablename__ = "team_groups"
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.String(32), nullable=False, unique=True)
    title = db.Column(db.String(200))
    is_forum = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    selected = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    notify = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    last_seen = db.Column(db.DateTime, nullable=False, default=utcnow)


class TeamTopic(db.Model):
    """A topic the bot created in the team group, so pressing the button again never makes a duplicate."""
    __tablename__ = "team_topics"
    __table_args__ = (db.UniqueConstraint("chat_id", "key", name="uq_team_topic"),)
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.String(32), nullable=False, index=True)
    key = db.Column(db.String(30), nullable=False)
    thread_id = db.Column(db.Integer)            # None for the built-in "General" topic
    message_id = db.Column(db.Integer)           # the pinned first message
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
