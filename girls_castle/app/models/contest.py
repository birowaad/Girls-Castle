"""The weekly contest (مسابقة الأسبوع) and the 20% discounts it gives.

Tower 1 (paid courses): each week, the fastest, most committed and careful student of a course wins 20% off her
next course. Tower 2 (Way to Speak, free challenges): members who meet the same conditions with the week's free
challenges win 20% off joining a Tower 1 course. The admin picks 1 to 3 winners a week (app/contest.py,
/admin/contest).

Payments are manual, so a discount is a code + a row here: when the winner asks for a seat, the discount is
attached to that seat ("reserved"); the team sees it on the batch page and charges 80%; confirming the payment
marks it "used". If the seat is withdrawn before payment, the discount goes back to her.
"""
from ..extensions import db
from .base import utcnow

AWARD_STATUSES = ["issued", "reserved", "used", "cancelled"]


class ContestAward(db.Model):
    __tablename__ = "contest_awards"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_contest_awards_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    tower = db.Column(db.Integer, nullable=False)                 # 1 = a paid course, 2 = the free challenges
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_contest_awards_batch", ondelete="SET NULL"),
                         index=True)                              # Tower 1: the batch she won in
    week_start = db.Column(db.Date, nullable=False, index=True)   # the Sunday that starts the contest week
    percent = db.Column(db.Integer, nullable=False, default=20)
    code = db.Column(db.String(16), unique=True, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="issued", index=True)
    enrollment_id = db.Column(db.Integer, db.ForeignKey("enrollments.id", name="fk_contest_awards_enrollment",
                                                        ondelete="SET NULL"), index=True)
    used_at = db.Column(db.DateTime)
    awarded_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_contest_awards_by", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    user = db.relationship("User", foreign_keys=[user_id])
    batch = db.relationship("Batch")
    enrollment = db.relationship("Enrollment")
    awarded_by = db.relationship("User", foreign_keys=[awarded_by_id])

    def usable_for(self, batch):
        """An issued discount works on any course seat, except (Tower 1) the batch she won it in. Discounts do not add
        up: when the batch's own offer is as good, she keeps her code for a later course."""
        return (self.status == "issued" and not (self.tower == 1 and self.batch_id == batch.id)
                and (batch.discount_percent or 0) < self.percent)
