"""The automatic first mark for the weekly summary (app/courses/summary_score.py)."""
import json

from ..extensions import db
from .base import TimestampMixin, utcnow


class SummaryGuide(TimestampMixin, db.Model):
    """What a good summary of this lesson's video mentions. The trainer pastes the video's text and approves the key
    ideas; nothing is scored before she does. Only trainers see it."""
    __tablename__ = "summary_guides"
    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", name="fk_summary_guides_lesson", ondelete="CASCADE"),
                          nullable=False, unique=True)
    source = db.Column(db.Text)                      # the video's words
    ideas = db.Column(db.Text)                       # one key idea per line
    approved = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")   # +1 when the ideas change
    lesson = db.relationship("Lesson")

    def idea_list(self):
        return [x for x in (self.ideas or "").split("\n") if x]


class SummaryReview(TimestampMixin, db.Model):
    """The first mark of one recording. It is a suggestion: only LessonProgress.teacher_score counts anywhere.
    The score stays after the trainer marks, so the admin page can compare the two."""
    __tablename__ = "summary_reviews"
    id = db.Column(db.Integer, primary_key=True)
    progress_id = db.Column(db.Integer, db.ForeignKey("lesson_progress.id", name="fk_summary_reviews_progress",
                                                      ondelete="CASCADE"), nullable=False, unique=True)
    audio_key = db.Column(db.String(80), nullable=False)     # the recording it belongs to
    guide_version = db.Column(db.Integer, nullable=False)
    # waiting | done | listen (no fair score possible, see reason) | failed (gave up; the trainer marks as usual)
    state = db.Column(db.String(8), nullable=False, default="waiting", index=True)
    reason = db.Column(db.String(12))                # short | unclear | language | evidence
    score = db.Column(db.Integer)                    # 0-100, content only
    copied = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    transcript = db.Column(db.Text)                  # deleted together with the recording
    result = db.Column(db.Text)                      # JSON [{"idea", "v": full|part|none|check, "quote"}]
    tries = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    next_try_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    claimed_at = db.Column(db.DateTime)              # a worker is on it now
    progress = db.relationship("LessonProgress")

    def items(self):
        return json.loads(self.result) if self.result else []

    def count(self, *verdicts):
        return sum(1 for i in self.items() if i["v"] in verdicts)
