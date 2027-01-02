"""Questions Dalila could not answer, sent by the member herself to the team (app/companion/support.py)."""
from ..extensions import db
from .base import TimestampMixin

SUPPORT_STATUSES = ("open", "answered", "closed")


class SupportQuestion(TimestampMixin, db.Model):
    __tablename__ = "support_questions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_support_questions_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    page = db.Column(db.String(120))                     # where she was when she asked
    source = db.Column(db.String(10), nullable=False, default="site", server_default="site")      # site | telegram
    status = db.Column(db.String(10), nullable=False, default="open", server_default="open", index=True)
    answer = db.Column(db.Text)
    answered_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_support_questions_answered_by", ondelete="SET NULL"))
    answered_at = db.Column(db.DateTime)
    # «teach Dalila»: the answer is general, so she gives it to every member who asks something like `general`
    taught = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    general = db.Column(db.String(200))

    user = db.relationship("User", foreign_keys=[user_id])
    answered_by = db.relationship("User", foreign_keys=[answered_by_id])
