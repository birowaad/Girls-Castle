"""Members' suggestions for improving the platform (the "help us improve" survey).

Each suggestion is copied to a GitHub issue (app/suggestions.py) so the dev team reads it there.
Work starts only after an admin (or the dev team on GitHub) approves it.
"""
from ..extensions import db
from .base import TimestampMixin

SUGGESTION_CATEGORIES = ("feature", "problem", "content", "design", "other")
SUGGESTION_AREAS = ("general", "courses", "practice", "events", "community", "bookclub", "coach", "account")
SUGGESTION_STATUSES = ("pending", "approved", "rejected", "done")


class Suggestion(TimestampMixin, db.Model):
    __tablename__ = "suggestions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_suggestions_user_id"), nullable=False, index=True)
    category = db.Column(db.String(12), nullable=False, default="feature")
    area = db.Column(db.String(12), nullable=False, default="general")
    title = db.Column(db.String(120), nullable=False)
    body = db.Column(db.Text, nullable=False)
    importance = db.Column(db.Integer)                 # 1-3: nice to have · helpful · very important
    status = db.Column(db.String(10), nullable=False, default="pending", server_default="pending", index=True)
    admin_note = db.Column(db.Text)                    # shown to the member with the decision
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_suggestions_reviewed_by_id"))
    reviewed_at = db.Column(db.DateTime)
    issue_number = db.Column(db.Integer)               # GitHub issue, once sent
    issue_url = db.Column(db.String(255))
    sync_error = db.Column(db.String(255))             # last GitHub error, so the admin can retry

    user = db.relationship("User", foreign_keys=[user_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])

    @property
    def ref(self):
        return f"S-{self.id}"
