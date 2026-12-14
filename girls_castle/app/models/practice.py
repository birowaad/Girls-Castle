"""Placement test, practice rooms (with breakouts), member events and course content."""
import secrets

from ..extensions import db
from .base import TimestampMixin, BilingualMixin, utcnow


class PlacementAttempt(TimestampMixin, db.Model):
    """Microphone-only placement test. Scores are an automatic estimate; a trainer confirms the level."""
    __tablename__ = "placement_attempts"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    quiz_score = db.Column(db.Integer, nullable=False, default=0)
    speaking_score = db.Column(db.Integer, nullable=False, default=0)
    total = db.Column(db.Integer, nullable=False, default=0)
    suggested_level = db.Column(db.String(8), nullable=False)
    details = db.Column(db.Text)  # JSON: per-task transcript + metrics
    audio_files = db.Column(db.Text)  # comma separated stored file names (private uploads)
    status = db.Column(db.String(12), default="submitted", nullable=False)  # submitted | confirmed
    confirmed_level = db.Column(db.String(8))
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    user = db.relationship("User", foreign_keys=[user_id])

    def audio_list(self):
        return (self.audio_files or "").split(",") if self.audio_files else []


class PracticeRoom(TimestampMixin, db.Model):
    """A speaking-practice room with text chat and an audio-only voice room. Breakouts have a parent."""
    __tablename__ = "practice_rooms"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    level = db.Column(db.String(8))
    host_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), index=True)
    voice_name = db.Column(db.String(64), unique=True, nullable=False, default=lambda: "GirlsCastle-" + secrets.token_hex(6))
    capacity = db.Column(db.Integer, default=12, nullable=False)
    is_open = db.Column(db.Boolean, default=True, nullable=False, index=True)

    host = db.relationship("User")
    parent = db.relationship("PracticeRoom", remote_side=[id], backref=db.backref("breakouts", order_by="PracticeRoom.id"))
    members = db.relationship("RoomMember", back_populates="room", cascade="all, delete-orphan")
    messages = db.relationship("ChatMessage", back_populates="room", cascade="all, delete-orphan")

    def member_ids(self):
        return [m.user_id for m in self.members]


class RoomMember(TimestampMixin, db.Model):
    __tablename__ = "room_members"
    __table_args__ = (db.UniqueConstraint("room_id", "user_id", name="uq_room_member"),)
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    room = db.relationship("PracticeRoom", back_populates="members")
    user = db.relationship("User")


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.String(1000), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    is_hidden = db.Column(db.Boolean, default=False, nullable=False)
    room = db.relationship("PracticeRoom", back_populates="messages")
    user = db.relationship("User")


class Event(TimestampMixin, db.Model):
    """A scheduled practice discussion (opened by any member) or an official community event (staff)."""
    __tablename__ = "events"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(12), default="practice", nullable=False)  # practice | official
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text)
    category = db.Column(db.String(40))
    level = db.Column(db.String(8))
    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    duration_minutes = db.Column(db.Integer, default=45, nullable=False)
    capacity = db.Column(db.Integer, default=8, nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"))
    is_published = db.Column(db.Boolean, default=True, nullable=False)

    creator = db.relationship("User")
    room = db.relationship("PracticeRoom")
    rsvps = db.relationship("EventRSVP", back_populates="event", cascade="all, delete-orphan")

    def seats_left(self):
        return max(self.capacity - len(self.rsvps), 0)


class EventRSVP(TimestampMixin, db.Model):
    __tablename__ = "event_rsvps"
    __table_args__ = (db.UniqueConstraint("event_id", "user_id", name="uq_event_rsvp"),)
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    event = db.relationship("Event", back_populates="rsvps")
    user = db.relationship("User")


class CourseModule(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "course_modules"
    id = db.Column(db.Integer, primary_key=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), nullable=False, index=True)
    title_en = db.Column(db.String(200), nullable=False)
    title_ar = db.Column(db.String(200), nullable=False)
    position = db.Column(db.Integer, default=0, nullable=False)
    program = db.relationship("Program", backref=db.backref("modules", order_by="CourseModule.position", cascade="all, delete-orphan"))
    lessons = db.relationship("Lesson", back_populates="module", cascade="all, delete-orphan", order_by="Lesson.position")


LESSON_KINDS = ["video", "task", "reading"]


class Lesson(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "lessons"
    id = db.Column(db.Integer, primary_key=True)
    module_id = db.Column(db.Integer, db.ForeignKey("course_modules.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), default="video", nullable=False)
    title_en = db.Column(db.String(200), nullable=False)
    title_ar = db.Column(db.String(200), nullable=False)
    body_en = db.Column(db.Text)
    body_ar = db.Column(db.Text)
    video_url = db.Column(db.String(500))
    position = db.Column(db.Integer, default=0, nullable=False)
    module = db.relationship("CourseModule", back_populates="lessons")

    def youtube_id(self):
        import re
        if not self.video_url:
            return None
        m = re.search(r"(?:youtu\.be/|v=|embed/|shorts/)([A-Za-z0-9_-]{11})", self.video_url)
        return m.group(1) if m else None


class LessonProgress(TimestampMixin, db.Model):
    __tablename__ = "lesson_progress"
    __table_args__ = (db.UniqueConstraint("user_id", "lesson_id", name="uq_lesson_progress"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id"), nullable=False, index=True)
    status = db.Column(db.String(12), default="started", nullable=False)  # started | completed
    watched_seconds = db.Column(db.Integer, default=0, nullable=False)
    submission = db.Column(db.Text)
    completed_at = db.Column(db.DateTime)
    lesson = db.relationship("Lesson")
    user = db.relationship("User")
