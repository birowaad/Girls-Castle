"""Members' ratings of the platform. One review per member (she can update it); only reviews the member agreed
to publish AND that an admin approved appear in "What members say"."""
from ..extensions import db
from .base import TimestampMixin

REVIEW_ASPECTS = ("ease", "sessions", "progress")   # easy to use · sessions & trainers · my English improved
REVIEW_STATUSES = ("pending", "approved", "hidden")


class PlatformReview(TimestampMixin, db.Model):
    __tablename__ = "platform_reviews"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_platform_reviews_user_id"), nullable=False, unique=True, index=True)
    rating = db.Column(db.Integer, nullable=False)            # overall 1–5
    ease = db.Column(db.Integer)                              # 1–5
    sessions = db.Column(db.Integer)                          # 1–5
    progress = db.Column(db.Integer)                          # 1–5
    recommend = db.Column(db.Boolean)                         # would recommend to a friend
    comment = db.Column(db.Text)
    can_publish = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    status = db.Column(db.String(12), nullable=False, default="pending", server_default="pending", index=True)

    user = db.relationship("User")

    @property
    def public(self):
        return self.status == "approved" and self.can_publish and bool((self.comment or "").strip())

    def display_name(self):
        """First name only, to protect privacy."""
        return (self.user.full_name or "").split(" ")[0] if self.user else ""
