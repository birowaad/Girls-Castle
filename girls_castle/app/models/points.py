"""Castle points that can be spent, and settings the admin can change from the dashboard.

Castle points are *earned* from what she does (journey.points: sessions, practice minutes, lessons, tasks,
challenges...). They are computed, never stored, so her title never depends on what she spends. What she spends
(a placement-test retake before the month is up, a missed day of her streak) is written here, one row per spend, and her
*balance* = earned - spent (app/points.py).
"""
from ..extensions import db
from .base import utcnow


class SiteSetting(db.Model):
    """A small value the admin can change without a new deploy (e.g. how many points a retake costs)."""
    __tablename__ = "site_settings"
    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.String(200), nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)


POINT_SPEND_REASONS = ["placement_retake", "streak_restore"]


class PointSpend(db.Model):
    """Points she spent. Rows are never edited; a refund would be a negative row."""
    __tablename__ = "point_spends"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    points = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(30), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
