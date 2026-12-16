"""The Book Club: English books read together on a schedule, with the PDF on the platform and voice discussions.

A book has an optional PDF (a LessonFile row with book_id set, so it uses the same upload, page-picture and
R2 storage pipeline as course files), a reading schedule split into parts, and discussion sessions (Events
with book_id set, each with its own voice room). "Short reads" are the former graded stories: a few
paragraphs of text shown on the page, with read-aloud, vocabulary and questions.
"""
from ..extensions import db
from .base import TimestampMixin, BilingualMixin, utcnow

BOOK_LEVELS = ["A1", "A2", "B1", "B2", "C1"]
BOOK_KINDS = ["book", "short"]                       # short = a short read shown as text (the old stories)
BOOK_STATUSES = ["reading", "vote", "upcoming", "finished"]  # vote = one of the (at most 2) books members choose between
VOTE_MAX = 2
BOOK_RIGHTS = ["public_domain", "permission", "own"]  # what lets the club share the PDF


class Book(TimestampMixin, BilingualMixin, db.Model):
    __tablename__ = "books"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(8), nullable=False, default="book", server_default="book", index=True)
    title = db.Column(db.String(200), nullable=False)          # English title
    author = db.Column(db.String(160))
    level = db.Column(db.String(4), nullable=False, index=True)
    status = db.Column(db.String(10), nullable=False, default="upcoming", server_default="upcoming")
    summary_en = db.Column(db.Text)
    summary_ar = db.Column(db.Text)
    body = db.Column(db.Text)            # short reads: the text itself
    glossary = db.Column(db.Text)        # one "word = المعنى" per line
    questions = db.Column(db.Text)       # discussion questions for the whole book, one per line
    rights = db.Column(db.String(16))    # BOOK_RIGHTS, required before a PDF is shared
    rights_note = db.Column(db.String(300))   # e.g. "Project Gutenberg, public domain" / "permission from the author"
    external_url = db.Column(db.String(500))  # a free, legal copy elsewhere (optional)
    allow_download = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    position = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    is_published = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    legacy_story_id = db.Column(db.Integer, unique=True)   # copied from the old story library (keeps old links working)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_books_creator", ondelete="SET NULL"))

    parts = db.relationship("BookPart", back_populates="book", cascade="all, delete-orphan",
                            order_by="BookPart.position", passive_deletes=True)
    readers = db.relationship("BookReader", back_populates="book", cascade="all, delete-orphan", passive_deletes=True)

    @property
    def is_short(self):
        return self.kind == "short"

    def pdf(self, ready_only=True):
        """The book's PDF file row (the newest one), or None."""
        files = [f for f in self.files if f.kind == "pdf" and (f.status == "ready" or not ready_only)]
        return files[-1] if files else None

    def glossary_pairs(self):
        out = []
        for line in (self.glossary or "").splitlines():
            if "=" in line:
                w, m = line.split("=", 1)
                out.append((w.strip(), m.strip()))
        return out

    def question_list(self):
        return [q.strip() for q in (self.questions or "").splitlines() if q.strip()]

    def current_part(self, today=None):
        """The part the club is reading now: the first one whose read-by date has not passed."""
        today = today or utcnow().date()
        for p in self.parts:
            if p.read_by and p.read_by >= today:
                return p
        return None


class BookPart(TimestampMixin, db.Model):
    """One step of the reading schedule: a chapter or a group of chapters, with a read-by date."""
    __tablename__ = "book_parts"
    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id", name="fk_book_parts_book", ondelete="CASCADE"),
                        nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    title = db.Column(db.String(200), nullable=False)       # e.g. "Chapters 1–3"
    start_page = db.Column(db.Integer)                      # PDF page to open at
    end_page = db.Column(db.Integer)
    read_by = db.Column(db.Date)
    questions = db.Column(db.Text)                          # discussion questions for this part, one per line
    book = db.relationship("Book", back_populates="parts")

    def question_list(self):
        return [q.strip() for q in (self.questions or "").splitlines() if q.strip()]

    def pages_label(self):
        # wrapped in a left-to-right isolate so "4–6" does not read "6–4" inside Arabic text
        if self.start_page and self.end_page:
            return f"\u2066{self.start_page}–{self.end_page}\u2069"
        return str(self.start_page or "")


class BookReader(TimestampMixin, db.Model):
    """A member reading a book with the club, and the parts she has finished."""
    __tablename__ = "book_readers"
    __table_args__ = (db.UniqueConstraint("book_id", "user_id", name="uq_book_reader"),)
    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id", name="fk_book_readers_book", ondelete="CASCADE"),
                        nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_book_readers_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    done_parts = db.Column(db.String(500), nullable=False, default="", server_default="")   # comma-separated part ids
    last_page = db.Column(db.Integer)
    book = db.relationship("Book", back_populates="readers")
    user = db.relationship("User")

    def done_ids(self):
        return {int(x) for x in (self.done_parts or "").split(",") if x.isdigit()}

    def set_done(self, part_id, done=True):
        ids = self.done_ids()
        (ids.add if done else ids.discard)(part_id)
        self.done_parts = ",".join(str(i) for i in sorted(ids))


class BookVote(TimestampMixin, db.Model):
    """A member's choice for the next book. One vote per member among the current candidates."""
    __tablename__ = "book_votes"
    __table_args__ = (db.UniqueConstraint("book_id", "user_id", name="uq_book_vote"),)
    id = db.Column(db.Integer, primary_key=True)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id", name="fk_book_votes_book", ondelete="CASCADE"),
                        nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", name="fk_book_votes_user", ondelete="CASCADE"),
                        nullable=False, index=True)
    book = db.relationship("Book", backref=db.backref("votes", cascade="all, delete-orphan", passive_deletes=True))
