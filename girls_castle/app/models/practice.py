"""Placement test, practice rooms (with breakouts), member events and course content."""
import secrets
from datetime import timedelta

from ..extensions import db
from .base import TimestampMixin, BilingualMixin, utcnow


class PlacementAttempt(TimestampMixin, db.Model):
    """Microphone-only placement test. Scores are an automatic estimate; a trainer confirms the level."""
    __tablename__ = "placement_attempts"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    quiz_score = db.Column(db.Integer, nullable=False, default=0)   # tests before the speaking-only one
    speaking_score = db.Column(db.Integer, nullable=False, default=0)
    total = db.Column(db.Integer, nullable=False, default=0)
    suggested_level = db.Column(db.String(8), nullable=False)
    details = db.Column(db.Text)  # JSON: per-task transcript + metrics
    audio_files = db.Column(db.Text)  # comma separated stored file names (private uploads)
    status = db.Column(db.String(12), default="submitted", nullable=False)  # submitted | confirmed
    confirmed_level = db.Column(db.String(8))
    # Trainer assessment after listening: rubric (1-5 per criterion) -> trainer_score 0-100,
    # combined with the automatic scores into final_score (see placement.scoring.final_score).
    trainer_rubric = db.Column(db.Text)  # JSON {"fluency": 1-5, "pronunciation": .., "grammar": .., "vocabulary": ..}
    trainer_score = db.Column(db.Integer)
    trainer_comment = db.Column(db.Text)
    final_score = db.Column(db.Integer)
    reviewed_at = db.Column(db.DateTime)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    user = db.relationship("User", foreign_keys=[user_id])
    reviewer = db.relationship("User", foreign_keys=[reviewed_by_id])

    def audio_list(self):
        return (self.audio_files or "").split(",") if self.audio_files else []

    @property
    def level_known(self):
        """False while her answers are being heard, or when only the trainer can tell (no words were recognised)."""
        import json
        if self.status == "confirmed":
            return True
        d = json.loads(self.details or "{}")
        return d.get("v") != 2 or bool(d.get("speech_recognised"))

    def rubric(self):
        import json
        try:
            return json.loads(self.trainer_rubric or "{}")
        except ValueError:
            return {}


class PlacementAudio(db.Model):
    """A placement recording kept in the database, so it survives server restarts and redeploys
    (Render's local disk is wiped on every restart, which made trainers' playback fail)."""
    __tablename__ = "placement_audio"
    __table_args__ = (db.UniqueConstraint("attempt_id", "n", name="uq_placement_audio"),)
    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("placement_attempts.id", name="fk_placement_audio_attempt", ondelete="CASCADE"),
                           nullable=False, index=True)
    n = db.Column(db.Integer, nullable=False)          # task number
    mime = db.Column(db.String(40), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class GuestPlacement(db.Model):
    """The same test taken without an account, from the public link (/level, app/placement/guest.py). Only the secret token
    opens it. The recordings and the text live for GUEST_KEEP_DAYS; if she signs up in time they move to her account
    as an ordinary PlacementAttempt. What stays here is a bare count: when, from which link, which level."""
    __tablename__ = "guest_placements"
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(32), unique=True, nullable=False, default=lambda: secrets.token_urlsafe(18))
    source = db.Column(db.String(20))                  # /level?ref=telegram
    speaking_score = db.Column(db.Integer, nullable=False, default=0)
    total = db.Column(db.Integer, nullable=False, default=0)
    suggested_level = db.Column(db.String(8), nullable=False, default="A1-A2")
    details = db.Column(db.Text)                       # as PlacementAttempt.details; NULL = moved or deleted
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    claimed_at = db.Column(db.DateTime)                # she saved it to an account
    status = "submitted"                               # no trainer sees it before she has an account

    @property
    def level_known(self):
        import json
        return bool(json.loads(self.details or "{}").get("speech_recognised"))


class GuestPlacementAudio(db.Model):
    """The recordings of a GuestPlacement, until they are moved to her account or deleted."""
    __tablename__ = "guest_placement_audio"
    __table_args__ = (db.UniqueConstraint("guest_id", "n", name="uq_guest_placement_audio"),)
    id = db.Column(db.Integer, primary_key=True)
    guest_id = db.Column(db.Integer, db.ForeignKey("guest_placements.id", name="fk_guest_placement_audio", ondelete="CASCADE"),
                         nullable=False, index=True)
    n = db.Column(db.Integer, nullable=False)
    mime = db.Column(db.String(40), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)


ROOM_MINUTES = [15, 20, 25, 30, 45]   # lengths a member can pick for a live room
ROOM_DEFAULT_MINUTES = 20
ROOM_SEATS = [2, 3, 4, 5, 6, 8, 10, 12]
PRESENT_SECONDS = 90             # a member whose page stopped checking in for this long has left (frees her seat)
ROOM_EXTEND_MINUTES = 5
ROOM_MAX_MINUTES = 60


class PracticeRoom(TimestampMixin, db.Model):
    """A speaking-practice room with text chat and a voice room (cameras optional). Breakouts have a parent."""
    __tablename__ = "practice_rooms"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    level = db.Column(db.String(8))
    host_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), index=True)
    voice_name = db.Column(db.String(64), unique=True, nullable=False, default=lambda: "GirlsCastle-" + secrets.token_hex(6))
    capacity = db.Column(db.Integer, default=12, nullable=False)
    is_open = db.Column(db.Boolean, default=True, nullable=False, index=True)
    # Timed live rooms: the creator picks the length (ROOM_MINUTES); the room closes by itself at ends_at.
    # NULL = no timer (older rooms).
    duration_minutes = db.Column(db.Integer)
    ends_at = db.Column(db.DateTime, index=True)
    # Private course rooms (app/courses/partners.py): "pair" = a daily partner call (only that pair), "live" = a
    # batch's live session (only that batch). NULL = an ordinary room listed for every member.
    kind = db.Column(db.String(8))
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_practice_rooms_batch", ondelete="SET NULL"))
    # The host locked the cameras: nobody but the room's managers may turn one on (its breakouts follow it).
    cams_locked = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    # "Mute everyone": only the room's managers, and members they allow (RoomLimit), may open their microphones.
    # Each room has its own: members sent to a breakout room can talk there.
    mics_locked = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    # A tower challenge's room that already got its one extension (app/tower_rooms.py)
    extended = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())

    host = db.relationship("User")
    parent = db.relationship("PracticeRoom", remote_side=[id], backref=db.backref("breakouts", order_by="PracticeRoom.id"))
    members = db.relationship("RoomMember", back_populates="room", cascade="all, delete-orphan")
    messages = db.relationship("ChatMessage", back_populates="room", cascade="all, delete-orphan")
    files = db.relationship("RoomFile", back_populates="room", cascade="all, delete-orphan", order_by="RoomFile.id")

    def member_ids(self):
        return [m.user_id for m in self.members]

    def seconds_left(self, now=None):
        if not self.ends_at:
            return None
        return max(int((self.ends_at - (now or utcnow())).total_seconds()), 0)

    def present(self, now=None):
        """Members who had the room open in the last PRESENT_SECONDS (the chat polls keep this fresh)."""
        cutoff = (now or utcnow()) - timedelta(seconds=PRESENT_SECONDS)
        return [m for m in self.members if (m.last_seen or m.created_at) >= cutoff]

    def is_full(self, now=None):
        return len(self.present(now)) >= self.capacity


class RoomMember(TimestampMixin, db.Model):
    __tablename__ = "room_members"
    __table_args__ = (db.UniqueConstraint("room_id", "user_id", name="uq_room_member"),)
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    last_seen = db.Column(db.DateTime, default=utcnow)   # last time her room page checked in
    wants_more = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())   # asked for the extension
    room = db.relationship("PracticeRoom", back_populates="members")
    user = db.relationship("User")


class RoomLimit(db.Model):
    """What the host decided about one member of a room. A row of its own, so leaving and coming back does not undo it.
    mic: True = she may talk although everyone is muted, False = closed for her, NULL = the room's rule (mics_locked).
    quiet: she cannot send comments or reactions (kept on the main room, so it holds in its breakout rooms too)."""
    __tablename__ = "room_limits"
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_room_limits_room", ondelete="CASCADE"),
                        primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_room_limits_user", ondelete="CASCADE"),
                        primary_key=True)
    mic = db.Column(db.Boolean)
    quiet = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.String(1000), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    is_hidden = db.Column(db.Boolean, default=False, nullable=False)
    is_pinned = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())   # one per room, on top
    room = db.relationship("PracticeRoom", back_populates="messages")
    user = db.relationship("User")


class RoomFile(db.Model):
    """A file attached to a room, and so to the event the room belongs to (app/practice/files.py)."""
    __tablename__ = "room_files"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_room_files_room", ondelete="CASCADE"),
                        nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_room_files_user", ondelete="SET NULL"))
    name = db.Column(db.String(160), nullable=False)    # what members see; never used as a path
    ext = db.Column(db.String(8), nullable=False)
    size = db.Column(db.Integer, nullable=False)
    storage = db.Column(db.String(8), nullable=False)   # "local" / "r2" (app/storage.py)
    key = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    room = db.relationship("PracticeRoom", back_populates="files")

    def size_label(self):
        return f"{self.size / 1048576:.1f} MB" if self.size >= 1048576 else f"{max(round(self.size / 1024), 1)} KB"


class Event(TimestampMixin, db.Model):
    """A scheduled practice discussion (opened by any member) or an official community event (staff)."""
    __tablename__ = "events"
    __table_args__ = (db.UniqueConstraint("template_id", "slot_at", name="uq_event_template_slot"),
                      db.UniqueConstraint("tower_card_id", name="uq_events_tower_card"))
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
    is_public = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())  # open to guests (e.g. the Thursday English Club)
    # What kind of event this is (see EVENT_TYPES); drives the category chips and the card picture.
    event_type = db.Column(db.String(20), default="speaking", nullable=False, server_default="speaking")
    is_featured = db.Column(db.Boolean, default=False, nullable=False, server_default=db.false())
    # Weekly repeats are stored as one Event per date sharing a series_id, so each date keeps its own seats and room.
    series_id = db.Column(db.String(16), index=True)
    repeat_days = db.Column(db.String(20))  # local weekdays, Monday=0, e.g. "0,2,4"
    repeat_until = db.Column(db.Date)
    template_id = db.Column(db.Integer, db.ForeignKey("event_templates.id", name="fk_events_template", ondelete="SET NULL"), index=True)
    # The template slot this event was made for (UTC). It stays put when staff move the event to another time, so
    # the hourly generator knows the slot is taken and does not create a second event.
    slot_at = db.Column(db.DateTime)
    # Book Club discussion: the book (and optionally the part of the reading schedule) it is about
    book_id = db.Column(db.Integer, db.ForeignKey("books.id", name="fk_events_book", ondelete="SET NULL"), index=True)
    book_part_id = db.Column(db.Integer, db.ForeignKey("book_parts.id", name="fk_events_book_part", ondelete="SET NULL"))
    # Course practice session (Tower 2 free courses, or a Tower 1 course): the course and optionally the lesson it is about.
    # The event's tower is its course's tower (app/tower2_courses.py event_tower).
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", name="fk_events_program", ondelete="SET NULL"), index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", name="fk_events_lesson", ondelete="SET NULL"))
    # The batch this event is for: all its students get the reminders without booking (app/events/audience.py)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_events_batch", ondelete="SET NULL"), index=True)
    # "paid" = only paid-course students, "all" = everyone, NULL = follow the weekly list (app/events/exclusive.py)
    access = db.Column(db.String(8))
    # Members per small room: NULL = automatic for its type, 0 = everyone stays together (app/wheel/service.py split_size)
    split_size = db.Column(db.Integer)
    # A session of a tower challenge: only the members the team added to its level enter (app/tower_challenge.py)
    tower_card_id = db.Column(db.Integer, db.ForeignKey("tower_cards.id", name="fk_events_tower_card", ondelete="SET NULL"))

    tower_card = db.relationship("TowerCard", back_populates="event")
    creator = db.relationship("User")
    room = db.relationship("PracticeRoom")
    book = db.relationship("Book", backref=db.backref("events", order_by="Event.starts_at"))
    book_part = db.relationship("BookPart")
    program = db.relationship("Program")
    lesson = db.relationship("Lesson")
    batch = db.relationship("Batch")
    rsvps = db.relationship("EventRSVP", back_populates="event", cascade="all, delete-orphan")

    def seats_left(self):
        return max(self.capacity - len(self.rsvps), 0)

    @property
    def ends_at(self):
        from datetime import timedelta
        return self.starts_at + timedelta(minutes=self.duration_minutes or 45)

    def repeat_day_list(self):
        return [int(d) for d in (self.repeat_days or "").split(",") if d.strip().isdigit()]


# Lengths offered when scheduling or editing an event.
EVENT_MINUTES = [15, 20, 25, 30, 45, 60, 90, 120]

# Event types shown as category chips. speaking = casual conversation, listening = shadowing,
# book_club = read together and pick out vocabulary (also used by the Book Club sessions).
EVENT_TYPES = ["speaking", "listening", "study", "book_club", "new_member", "coach", "club"]


class EventTemplate(TimestampMixin, db.Model):
    """A short recurring format (e.g. "Casual conversation, 20 min, every day 8 pm") that staff turn into
    real events a week at a time. Times are in platform time (Riyadh, UTC+3)."""
    __tablename__ = "event_templates"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text)
    event_type = db.Column(db.String(20), default="speaking", nullable=False)
    category = db.Column(db.String(40))
    level = db.Column(db.String(8))
    local_time = db.Column(db.String(5), nullable=False)  # "20:00", platform time
    weekdays = db.Column(db.String(20), nullable=False, default="0,1,2,3,4,5,6")  # Monday=0
    duration_minutes = db.Column(db.Integer, default=20, nullable=False)
    capacity = db.Column(db.Integer, default=8, nullable=False)
    host_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_event_templates_host"), nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    # a course's weekly practice session (Tower 2): copied onto every event made from this template
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", name="fk_event_templates_program", ondelete="CASCADE"), index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_event_templates_batch", ondelete="SET NULL"), index=True)
    access = db.Column(db.String(8))   # copied onto every event, see Event.access
    split_size = db.Column(db.Integer)   # the same, see Event.split_size
    # platform-time dates staff cancelled, e.g. "2026-12-28,2026-12-30": the generator leaves them empty
    skip_dates = db.Column(db.Text)
    host = db.relationship("User")
    program = db.relationship("Program")
    batch = db.relationship("Batch")

    def skipped(self):
        return set(filter(None, (self.skip_dates or "").split(",")))

    def weekday_list(self):
        return [int(d) for d in (self.weekdays or "").split(",") if d.strip().isdigit()]


class SavedEvent(TimestampMixin, db.Model):
    """A member's bookmark ("save to my events")."""
    __tablename__ = "event_saves"
    __table_args__ = (db.UniqueConstraint("event_id", "user_id", name="uq_event_save"),)
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id", name="fk_event_saves_event", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_event_saves_user", ondelete="CASCADE"), nullable=False, index=True)
    event = db.relationship("Event", backref=db.backref("saves", cascade="all, delete-orphan"))


class EventRSVP(TimestampMixin, db.Model):
    __tablename__ = "event_rsvps"
    __table_args__ = (db.UniqueConstraint("event_id", "user_id", name="uq_event_rsvp"),)
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    event = db.relationship("Event", back_populates="rsvps")
    user = db.relationship("User")


class EventInvite(db.Model):
    """A member invites a companion to an event she is going to (app/events/invites.py)."""
    __tablename__ = "event_invites"
    __table_args__ = (db.UniqueConstraint("event_id", "inviter_id", "invitee_id", name="uq_event_invite"),)
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id", name="fk_event_invites_event", ondelete="CASCADE"), nullable=False)
    inviter_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_event_invites_inviter", ondelete="CASCADE"), nullable=False, index=True)
    invitee_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_event_invites_invitee", ondelete="CASCADE"), nullable=False, index=True)
    status = db.Column(db.String(10), default="pending", nullable=False, server_default="pending")  # pending | accepted | declined
    # Her Telegram message (app/telegram/event_invites.py): when it was dealt with, and sent | skipped | refused
    told = db.Column(db.String(10))
    told_at = db.Column(db.DateTime, index=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    event = db.relationship("Event", backref=db.backref("invites", cascade="all, delete-orphan"))
    inviter = db.relationship("User", foreign_keys=[inviter_id])
    invitee = db.relationship("User", foreign_keys=[invitee_id])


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
    publish_at = db.Column(db.DateTime, index=True)  # scheduled release; NULL = visible now
    # set once members have been told the lesson opened (scheduled lessons are announced when they open)
    release_notified = db.Column(db.Boolean, nullable=False, default=False, server_default=db.true())
    # questions the platform marks by itself, one per line (see courses/tasks.py); NULL = none
    quiz = db.Column(db.Text)
    pass_pct = db.Column(db.Integer)       # pass mark for those questions; NULL = tasks.DEFAULT_PASS (60%)
    # Who checks a task: NULL = the platform (it counts as done once she sends it in), "teacher" = the trainer listens
    # and gives a mark (presentations, corrections). It still counts as done for her day when she sends it in.
    review_mode = db.Column(db.String(10))
    # Weekly plan (app/courses/week_plan.py): the lesson's place in the course week, set when the trainer fills a week.
    # week_no 1.. · weekday 0-6 (Python, 0 = Monday) · slot: presentation | shadowing | challenge. NULL = a lesson
    # added by hand. Its open date (publish_at) and due date are worked out from the batch's start date.
    week_no = db.Column(db.Integer)
    weekday = db.Column(db.Integer)
    slot = db.Column(db.String(12))
    # Last moment to send it on time (UTC). After it she can still send it, marked late, for LATE_GRACE more days.
    due_at = db.Column(db.DateTime)
    # Voice recording task: NULL = no recording; 0 = any length; N = at least N seconds (the daily challenge minutes).
    record_seconds = db.Column(db.Integer)
    # A live-session slot: the batch's Session it created (time, link, attendance). NULL for other lessons.
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", name="fk_lessons_session", ondelete="SET NULL"))
    module = db.relationship("CourseModule", back_populates="lessons")
    live_session = db.relationship("Session")

    def is_released(self):
        return self.publish_at is None or self.publish_at <= utcnow()

    @property
    def teacher_checked(self):
        return self.kind == "task" and self.review_mode == "teacher"

    @property
    def records(self):
        return self.record_seconds is not None

    def close_at(self):
        """After this moment nothing more can be sent (due date + the late grace). None = always open."""
        if not self.due_at:
            return None
        from ..courses.week_plan import LATE_GRACE
        return self.due_at + LATE_GRACE

    def is_closed(self, now=None):
        c = self.close_at()
        return bool(c and (now or utcnow()) > c)

    def local(self, field):
        """publish_at / due_at / close_at on the platform's clock (Riyadh). Pages show deadlines with week_plan.due_text."""
        from ..courses.tasks import LOCAL_OFFSET
        value = self.close_at() if field == "close_at" else getattr(self, field)
        return value + LOCAL_OFFSET if value else None

    def is_late(self, now=None):
        return bool(self.due_at and (now or utcnow()) > self.due_at)

    def is_held(self):
        """Imported and waiting for the trainer to schedule it (see telegram_import.HOLD_DATE)."""
        return self.publish_at is not None and self.publish_at.year >= 2099

    def ready_files(self):
        return [f for f in self.files if f.status == "ready"]

    def youtube_id(self):
        import re
        if not self.video_url:
            return None
        m = re.search(r"(?:youtu\.be/|v=|embed/|shorts/)([A-Za-z0-9_-]{11})", self.video_url)
        return m.group(1) if m else None


class StudySession(db.Model):
    """Tower 2 self-study: one timed stretch of studying a lesson alone (app/study.py). Minutes count in her profile
    hours like a session; points come from completing the lesson, not from minutes."""
    __tablename__ = "study_sessions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", ondelete="CASCADE"), nullable=False, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="SET NULL"))
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    ended_at = db.Column(db.DateTime)               # NULL while the timer runs
    minutes = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    lesson = db.relationship("Lesson")
    program = db.relationship("Program")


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
    score = db.Column(db.Integer)           # best score (0-100) on the lesson's auto-checked questions
    attempts = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    answers = db.Column(db.Text)            # her last answers as JSON {question index: text}
    # The trainer's mark for a task she checks herself (Lesson.review_mode == "teacher"): 0-100 and a short note.
    teacher_score = db.Column(db.Integer)
    teacher_feedback = db.Column(db.Text)
    graded_at = db.Column(db.DateTime)
    graded_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_lesson_progress_grader", ondelete="SET NULL"))
    # Her voice recording (lessons with record_seconds): stored object name + backend ("local" / "r2") and its length.
    # The file is deleted 30 days after her batch ends (courses/recording.purge_old); the length stays.
    audio_key = db.Column(db.String(80))
    audio_store = db.Column(db.String(8))
    audio_seconds = db.Column(db.Integer)
    # Sent after the lesson's due date: still counts as done, with fewer points and not "on time".
    is_late = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    lesson = db.relationship("Lesson")
    user = db.relationship("User", foreign_keys=[user_id])
    grader = db.relationship("User", foreign_keys=[graded_by_id])

    @property
    def awaiting_grade(self):
        return (self.status == "completed" and self.teacher_score is None and self.lesson is not None
                and self.lesson.review_mode == "teacher")


class PartnerPair(TimestampMixin, db.Model):
    """Who calls whom for one day's partner call (app/courses/partners.py): two students (three when the batch has an
    odd number), the same all week, and their private room. The trainer can swap students between pairs."""
    __tablename__ = "partner_pairs"
    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", name="fk_partner_pairs_lesson", ondelete="CASCADE"),
                          nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_partner_pairs_batch", ondelete="CASCADE"),
                         nullable=False, index=True)
    user_ids = db.Column(db.String(40), nullable=False)          # "12,30" or "12,30,41"
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_partner_pairs_room", ondelete="SET NULL"))
    # "Extend the call": minutes they added to the call that is running now, and who pressed last
    extra_minutes = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    extended_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_partner_pairs_extended_by", ondelete="SET NULL"))
    lesson = db.relationship("Lesson")
    batch = db.relationship("Batch")
    room = db.relationship("PracticeRoom")
    extended_by = db.relationship("User")

    def ids(self):
        return [int(x) for x in self.user_ids.split(",") if x]


class PartnerMove(TimestampMixin, db.Model):
    """She pressed "my partner is absent" (app/courses/partner_away.py) and joined another pair of the same day;
    to_pair_id NULL = no pair was open yet, she is on the waiting list."""
    __tablename__ = "partner_moves"
    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", name="fk_partner_moves_lesson", ondelete="CASCADE"),
                          nullable=False, index=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batches.id", name="fk_partner_moves_batch", ondelete="CASCADE"),
                         nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_partner_moves_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    from_pair_id = db.Column(db.Integer, db.ForeignKey("partner_pairs.id", name="fk_partner_moves_from", ondelete="CASCADE"),
                             nullable=False)
    to_pair_id = db.Column(db.Integer, db.ForeignKey("partner_pairs.id", name="fk_partner_moves_to", ondelete="CASCADE"))
    absent_ids = db.Column(db.String(40), nullable=False, default="", server_default="")   # who did not come, "12,30"
    moved_at = db.Column(db.DateTime)
    user = db.relationship("User")

    def absent(self):
        return [int(x) for x in self.absent_ids.split(",") if x]


class DailyChallenge(TimestampMixin, BilingualMixin, db.Model):
    """A speaking challenge for one day (optional per program). Without one, the coach uses its built-in bank."""
    __tablename__ = "daily_challenges"
    __table_args__ = (db.UniqueConstraint("day", "program_id", name="uq_daily_challenge"),)
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False, index=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"), index=True)
    prompt_en = db.Column(db.String(300), nullable=False)
    prompt_ar = db.Column(db.String(300), nullable=False)
    questions = db.Column(db.Text)  # follow-up questions, one per line (English)
    program = db.relationship("Program")


class CoachMessage(db.Model):
    """One turn in a member's conversation with the speaking coach bot."""
    __tablename__ = "coach_messages"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id"))  # NULL = general coach
    day = db.Column(db.Date, nullable=False, index=True)
    challenge_session_id = db.Column(db.String(64), nullable=True, index=True)
    completed = db.Column(db.Boolean, default=False, nullable=False)
    role = db.Column(db.String(10), nullable=False)  # member | coach
    body = db.Column(db.Text, nullable=False)
    tip = db.Column(db.Text)
    spoken = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


STORY_LEVELS = ["A1", "A2", "B1", "B2"]


class Story(TimestampMixin, db.Model):
    """ARCHIVE: the old graded story library. Every story was copied into the Book Club as a "short read"
    (models/bookclub.py, Book.legacy_story_id); the table is kept so nothing is lost and backups still match."""
    __tablename__ = "stories"
    id = db.Column(db.Integer, primary_key=True)
    level = db.Column(db.String(4), nullable=False, index=True)
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.Text, nullable=False)
    glossary = db.Column(db.Text)  # one "word = المعنى" per line
    questions = db.Column(db.Text)  # one question per line
    position = db.Column(db.Integer, default=0, nullable=False)
    is_published = db.Column(db.Boolean, default=True, nullable=False)

    def glossary_pairs(self):
        out = []
        for line in (self.glossary or "").splitlines():
            if "=" in line:
                w, m = line.split("=", 1)
                out.append((w.strip(), m.strip()))
        return out

    def question_list(self):
        return [q.strip() for q in (self.questions or "").splitlines() if q.strip()]


class VoicePeer(db.Model):
    """Someone currently connected to a room's built-in voice call (one live session per member per room)."""
    __tablename__ = "voice_peers"
    __table_args__ = (db.UniqueConstraint("room_id", "user_id", name="uq_voice_peer"),)
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    sid = db.Column(db.String(32), nullable=False)  # random per join, so a rejoin replaces the old connection
    muted = db.Column(db.Boolean, default=False, nullable=False)
    last_seen = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    # Media-server (SFU) mode: one session to publish her microphone, one to receive the others.
    sfu_pub = db.Column(db.String(64))
    sfu_sub = db.Column(db.String(64))
    track_name = db.Column(db.String(80))  # set once her microphone is published
    # Optional camera: cam = hers is on; view = she wants to receive the others' video (off = voice only, saves data).
    cam = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    view = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    cam_track = db.Column(db.String(80))   # media-server mode: set once her camera is published
    hand_at = db.Column(db.DateTime)       # raised hand: since when (first raised speaks first)
    # Session recording (made in the recorder's own browser, app/practice/routes.py): rec_id is set on the member
    # who is recording; rec_yes is the recording this member agreed to have her voice in.
    rec_id = db.Column(db.String(16))
    rec_yes = db.Column(db.String(16))
    react = db.Column(db.String(8))        # her last quick reaction (REACTIONS in app/practice/routes.py) and when
    react_at = db.Column(db.DateTime)
    net = db.Column(db.Integer)            # how good her connection is, 0-100, measured by her own browser (voice.js)
    user = db.relationship("User")


class VoiceSignal(db.Model):
    """Short-lived WebRTC handshake messages (offer / answer / network candidates) between two peers."""
    __tablename__ = "voice_signals"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id"), nullable=False, index=True)
    from_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    from_sid = db.Column(db.String(32), nullable=False)
    to_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    to_sid = db.Column(db.String(32), nullable=False)
    kind = db.Column(db.String(12), nullable=False)
    payload = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)


FEATURE_ART = ("books", "coffee", "film", "travel", "work", "family", "music", "festival")


class FeaturedTopic(TimestampMixin, BilingualMixin, db.Model):
    """Slides on the member home page, e.g. "December conversation topic". Managed by trainers."""
    __tablename__ = "featured_topics"
    id = db.Column(db.Integer, primary_key=True)
    eyebrow_en = db.Column(db.String(120))
    eyebrow_ar = db.Column(db.String(120))
    title_en = db.Column(db.String(160), nullable=False)
    title_ar = db.Column(db.String(160), nullable=False)
    text_en = db.Column(db.String(400))
    text_ar = db.Column(db.String(400))
    button_en = db.Column(db.String(60))
    button_ar = db.Column(db.String(60))
    link = db.Column(db.String(300))  # a page inside the platform, e.g. /community/... or /events/12
    art = db.Column(db.String(20), default="books", nullable=False)
    starts_on = db.Column(db.Date)
    ends_on = db.Column(db.Date)
    position = db.Column(db.Integer, default=1, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))

    def is_current(self, today):
        return self.is_active and (not self.starts_on or self.starts_on <= today) and (not self.ends_on or today <= self.ends_on)


class ReminderLog(db.Model):
    """One row per reminder sent, so a member never gets the same reminder twice (also across server workers)."""
    __tablename__ = "reminder_logs"
    __table_args__ = (db.UniqueConstraint("event_id", "user_id", "kind", name="uq_reminder"),)
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(db.Integer, db.ForeignKey("events.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    kind = db.Column(db.String(8), nullable=False)  # 24h | 30m
    telegram_ok = db.Column(db.Boolean, default=False, nullable=False)
    sent_at = db.Column(db.DateTime, default=utcnow, nullable=False)



class VoiceSession(db.Model):
    """One visit of a member to a room's voice call, from her first entry, short absences included. Every heartbeat
    (the browser's poll, every few seconds) adds the time since the last one; the rules are in app/journey.py."""
    __tablename__ = "voice_sessions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_voice_sessions_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_voice_sessions_room", ondelete="SET NULL"),
                        index=True)
    sid = db.Column(db.String(32), nullable=False, index=True)   # her latest VoicePeer join in this visit
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    last_beat = db.Column(db.DateTime, nullable=False, default=utcnow)
    muted_since = db.Column(db.DateTime)                          # muted without a break since then
    seconds = db.Column(db.Integer, nullable=False, default=0, server_default="0")   # what counts (bridged included)
    counted_to = db.Column(db.DateTime)                           # the last moment that counted
    away_seconds = db.Column(db.Integer, nullable=False, default=0, server_default="0")     # her short absences
    bridged_seconds = db.Column(db.Integer, nullable=False, default=0, server_default="0")  # ... counted in seconds


class RoomPlayer(db.Model):
    """The lesson a room is watching together (app/practice/player.py): which one, playing or paused, and where.
    One row per room; kind NULL = nothing on."""
    __tablename__ = "room_players"
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_room_players_room", ondelete="CASCADE"),
                        primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_room_players_user", ondelete="CASCADE"),
                        nullable=False)                   # who started it: her player leads
    kind = db.Column(db.String(8))                        # yt | file | url
    ref = db.Column(db.String(500))                       # YouTube id, LessonFile id, or the video's address
    title = db.Column(db.String(200))
    playing = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    position = db.Column(db.Float, nullable=False, default=0, server_default="0")   # seconds, at updated_at
    version = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    user = db.relationship("User")


class RoomScreen(db.Model):
    """Light screen sharing for slow networks: the latest picture of one member's shared screen in a room.
    The sharer's browser sends a small JPEG only when her screen changed (at most every few seconds); the others
    ask for the version number and download the picture only when it is new. One row per room."""
    __tablename__ = "room_screens"
    room_id = db.Column(db.Integer, db.ForeignKey("practice_rooms.id", name="fk_room_screens_room", ondelete="CASCADE"),
                        primary_key=True)
    sharer_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_room_screens_sharer", ondelete="CASCADE"),
                          nullable=False)
    frame = db.Column(db.LargeBinary)
    version = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    sharer = db.relationship("User")
