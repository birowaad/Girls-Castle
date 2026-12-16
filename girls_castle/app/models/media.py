"""Course media kept on the platform (moved off Telegram) and Telegram-export imports."""
from sqlalchemy.orm import deferred

from ..extensions import db
from .base import TimestampMixin, utcnow

MEDIA_KINDS = ["video", "audio", "pdf", "image", "doc"]
FILE_STATUSES = ["missing", "processing", "ready", "failed"]


class LessonFile(TimestampMixin, db.Model):
    """A video, voice note, PDF, picture or document attached to a lesson (or a Book Club book's PDF).
    Stored on the server disk or in Cloudflare R2; members only reach it through permission-checked routes."""
    __tablename__ = "lesson_files"
    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", name="fk_lesson_files_lesson", ondelete="CASCADE"),
                          nullable=True, index=True)   # NULL for a book's PDF
    book_id = db.Column(db.Integer, db.ForeignKey("books.id", name="fk_lesson_files_book", ondelete="CASCADE"),
                        index=True)
    kind = db.Column(db.String(10), nullable=False)                      # MEDIA_KINDS
    status = db.Column(db.String(10), nullable=False, default="missing")  # FILE_STATUSES
    storage = db.Column(db.String(8))                                     # local | r2
    key = db.Column(db.String(120), unique=True)                          # random object name, never user input
    original_name = db.Column(db.String(200))
    source_ref = db.Column(db.String(300), index=True)                    # path inside a Telegram export, for matching
    mime = db.Column(db.String(80))
    size = db.Column(db.BigInteger)
    pages = db.Column(db.Integer, nullable=False, default=0, server_default="0")   # PDFs are shown as page images
    duration = db.Column(db.Integer)                                       # seconds (audio / video)
    position = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    allow_download = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    error = db.Column(db.String(200))
    # Readable text version for screen readers: extracted from PDFs on upload, editable by trainers
    # (they can also add a transcript of a voice note or a description of a picture or video).
    text = deferred(db.Column(db.Text))
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_lesson_files_uploader"))
    lesson = db.relationship("Lesson", backref=db.backref("files", order_by="LessonFile.position",
                                                           cascade="all, delete-orphan", passive_deletes=True))
    book = db.relationship("Book", backref=db.backref("files", order_by="LessonFile.id",
                                                       cascade="all, delete-orphan", passive_deletes=True))

    @property
    def ready(self):
        return self.status == "ready"

    def page_key(self, n):
        return f"{self.key}.p{n}.webp"

    def all_keys(self):
        if not self.key:
            return []
        return [self.key] + [self.page_key(n) for n in range(1, (self.pages or 0) + 1)]


class TelegramImport(TimestampMixin, db.Model):
    """A Telegram Desktop export (result.json) being turned into course lessons."""
    __tablename__ = "telegram_imports"
    id = db.Column(db.Integer, primary_key=True)
    program_id = db.Column(db.Integer, db.ForeignKey("programs.id", name="fk_telegram_imports_program", ondelete="CASCADE"),
                           nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_telegram_imports_user"))
    channel_name = db.Column(db.String(200))
    items = deferred(db.Column(db.Text, nullable=False))   # parsed posts as JSON
    status = db.Column(db.String(12), nullable=False, default="preview")  # preview | created
    lessons_created = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    program = db.relationship("Program")
