"""Book Club (نادي الكتاب): the club's shelves, a book's page (schedule, questions, discussions), the PDF reader.

- Short reads (the former story library) stay open to everyone, guests included.
- A book's PDF is read page by page (small pictures, kind to slow networks) by signed-in accounts;
  the original file can be downloaded only when the admin allowed it.
- Discussions are Events with book_id set; each has its own voice room (see events.routes.new).
"""
from datetime import timedelta

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import current_user, login_required

from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Book, BookPart, BookReader, BookVote, Event, EventRSVP, ProgressRecord, BOOK_LEVELS, LEVELS, VOTE_MAX
from ..models.base import utcnow

bp = Blueprint("bookclub", __name__)

PAGE_STEP = 6   # pages shown at once in the reader: small enough for a weak connection


def _published(book_id):
    book = db.get_or_404(Book, book_id)
    if not book.is_published and not (current_user.is_authenticated and _can_manage()):
        abort(404)
    return book


def _can_manage():
    return current_user.is_staff or current_user.has_role("trainer")


def _reader(book):
    if not current_user.is_authenticated:
        return None
    return BookReader.query.filter_by(book_id=book.id, user_id=current_user.id).first()


def _upcoming(book):
    now = utcnow()
    return (Event.query.filter(Event.book_id == book.id, Event.is_published.is_(True),
                               Event.starts_at >= now - timedelta(hours=2))
            .order_by(Event.starts_at).all())


def _log(note):
    note = note[:300]
    if not ProgressRecord.query.filter_by(user_id=current_user.id, note=note).first():
        db.session.add(ProgressRecord(user_id=current_user.id, kind="activity", note=note))


@bp.route("/")
def index():
    level = request.args.get("level")
    if level not in BOOK_LEVELS:
        level = None
    books = (Book.query.filter_by(kind="book", is_published=True)
             .order_by(Book.position, Book.id).all())
    shelves = {s: [b for b in books if b.status == s] for s in ("reading", "vote", "upcoming", "finished")}
    candidates = shelves["vote"][:VOTE_MAX]   # members only ever see one or two books to choose between
    counts = {b.id: len(b.votes) for b in candidates}
    my_vote = None
    if current_user.is_authenticated and candidates:
        v = BookVote.query.filter(BookVote.user_id == current_user.id,
                                  BookVote.book_id.in_([b.id for b in candidates])).first()
        my_vote = v.book_id if v else None
    shorts = Book.query.filter_by(kind="short", is_published=True)
    if level:
        shorts = shorts.filter_by(level=level)
    shorts = shorts.order_by(Book.level, Book.position, Book.id).all()
    now = utcnow()
    upcoming = (Event.query.filter(Event.book_id.isnot(None), Event.is_published.is_(True),
                                   Event.starts_at >= now - timedelta(hours=2))
                .order_by(Event.starts_at).limit(40).all())
    next_by_book = {}
    for ev in upcoming:
        next_by_book.setdefault(ev.book_id, ev)
    mine = set()
    if current_user.is_authenticated:
        mine = {r.book_id for r in BookReader.query.filter_by(user_id=current_user.id)}
    return render_template("bookclub/index.html", shelves=shelves, shorts=shorts, levels=BOOK_LEVELS, level=level,
                           next_sessions=upcoming[:4], next_by_book=next_by_book, mine=mine,
                           candidates=candidates, counts=counts, total_votes=sum(counts.values()), my_vote=my_vote, today=now.date())


@bp.route("/<int:book_id>")
def book(book_id):
    book = _published(book_id)
    if book.is_short:
        more = (Book.query.filter(Book.kind == "short", Book.level == book.level, Book.is_published.is_(True),
                                  Book.id != book.id).order_by(Book.position).limit(4).all())
        return render_template("bookclub/short.html", st=book, more=more)
    reader = _reader(book)
    sessions = _upcoming(book)
    going = set()
    if current_user.is_authenticated and sessions:
        going = {r.event_id for r in EventRSVP.query.filter(EventRSVP.user_id == current_user.id,
                                                            EventRSVP.event_id.in_([e.id for e in sessions]))}
    now = utcnow()
    live_ids = {e.id for e in sessions
                if e.starts_at - timedelta(minutes=15) <= now <= e.starts_at + timedelta(minutes=e.duration_minutes + 30)}
    return render_template("bookclub/book.html", book=book, live_ids=live_ids, pdf=book.pdf(), reader=reader,
                           done=reader.done_ids() if reader else set(), sessions=sessions, going=going,
                           current=book.current_part(), readers=len(book.readers), levels=LEVELS,
                           event_level=_event_level(book.level), confirm=ConfirmForm())


def _event_level(level):
    return {"A1": "A1-A2", "A2": "A1-A2", "B1": "B1-B2", "B2": "B1-B2", "C1": "B2-C1"}.get(level)


@bp.route("/<int:book_id>/join", methods=["POST"])
@login_required
def join(book_id):
    book = _published(book_id)
    if not ConfirmForm().validate_on_submit() or book.is_short:
        abort(400)
    reader = _reader(book)
    if reader:
        db.session.delete(reader)
        flash(t("club.left"), "info")
    else:
        db.session.add(BookReader(book_id=book.id, user_id=current_user.id))
        flash(t("club.joined"), "success")
    db.session.commit()
    return redirect(url_for("bookclub.book", book_id=book.id))


@bp.route("/<int:book_id>/part/<int:part_id>", methods=["POST"])
@login_required
def part_done(book_id, part_id):
    book = _published(book_id)
    part = db.get_or_404(BookPart, part_id)
    if part.book_id != book.id or not ConfirmForm().validate_on_submit():
        abort(400)
    reader = _reader(book)
    if not reader:
        reader = BookReader(book_id=book.id, user_id=current_user.id)
        db.session.add(reader)
    done = part.id not in reader.done_ids()
    reader.set_done(part.id, done)
    if done:
        _log(f"Book Club: {book.title} · {part.title}")
        flash(t("club.part_marked"), "success")
    db.session.commit()
    return redirect(url_for("bookclub.book", book_id=book.id) + "#schedule")


@bp.route("/<int:book_id>/read-short", methods=["POST"])
def short_read(book_id):
    book = _published(book_id)
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=url_for("bookclub.book", book_id=book.id)))
    if not ConfirmForm().validate_on_submit():
        abort(400)
    _log(f"Story read: {book.title}")   # same note as the old story library, so earlier progress still counts
    db.session.commit()
    flash(t("stories.marked"), "success")
    return redirect(url_for("bookclub.book", book_id=book.id))


@bp.route("/<int:book_id>/vote", methods=["POST"])
@login_required
def vote(book_id):
    """Choose the next book. One vote among the current candidates; tapping your choice again takes it back."""
    book = _published(book_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    if book.status != "vote":
        flash(t("club.vote_closed"), "info")
        return redirect(url_for("bookclub.index"))
    candidate_ids = [b.id for b in Book.query.filter_by(kind="book", status="vote", is_published=True)]
    mine = BookVote.query.filter(BookVote.user_id == current_user.id, BookVote.book_id.in_(candidate_ids)).all()
    had_this = any(v.book_id == book.id for v in mine)
    for v in mine:
        db.session.delete(v)
    if not had_this:
        db.session.add(BookVote(book_id=book.id, user_id=current_user.id))
        flash(t("club.voted"), "success")
    db.session.commit()
    return redirect(url_for("bookclub.index") + "#vote")


# ---------------------------------------------------------------- PDF reader
def _book_pdf(book_id):
    book = _published(book_id)
    pdf = book.pdf()
    if not pdf or not pdf.key or book.is_short:
        abort(404)
    return book, pdf


def _private(resp):
    resp.headers["Cache-Control"] = "private, max-age=86400"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    if resp.status_code != 302:
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return resp


@bp.route("/<int:book_id>/read")
@login_required
def read(book_id):
    book, pdf = _book_pdf(book_id)
    reader = _reader(book)
    page = request.args.get("page", type=int) or (reader.last_page if reader and reader.last_page else 1)
    page = min(max(page, 1), pdf.pages or 1)
    last = min(page + PAGE_STEP - 1, pdf.pages or 1)
    if reader and reader.last_page != page:
        reader.last_page = page
        db.session.commit()
    texts = _page_texts(pdf.text or "", page, last)
    return render_template("bookclub/read.html", book=book, pdf=pdf, first=page, last=last, step=PAGE_STEP,
                           texts=texts, reader=reader)


def _page_texts(text, first, last):
    """Pick pages first..last out of the readable text (stored as "— n —" headed blocks by media.pdf_text)."""
    import re
    out = []
    for m in re.finditer(r"— (\d+) —\n(.*?)(?=\n\n— \d+ —\n|\Z)", text, re.S):
        if first <= int(m.group(1)) <= last:
            out.append((int(m.group(1)), m.group(2).strip()))
    return out


@bp.route("/<int:book_id>/page/<int:n>")
@login_required
def page(book_id, n):
    from ..storage import get_storage
    book, pdf = _book_pdf(book_id)
    if not 1 <= n <= (pdf.pages or 0):
        abort(404)
    return _private(get_storage(pdf.storage).serve(pdf.page_key(n), "image/webp"))


@bp.route("/<int:book_id>/pdf")
@login_required
def download(book_id):
    from ..storage import get_storage
    book, pdf = _book_pdf(book_id)
    if not (book.allow_download or _can_manage()):
        abort(403)
    name = "".join(c for c in book.title if c.isalnum() or c in " -_")[:80].strip() or f"book-{book.id}"
    return _private(get_storage(pdf.storage).serve(pdf.key, pdf.mime or "application/pdf",
                                                   download_name=name + ".pdf", as_attachment=True))
