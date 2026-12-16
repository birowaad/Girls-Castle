"""Admin side of the Book Club: books and short reads, the reading schedule, and the book's PDF.

Admins and trainers manage the club (as they managed the story library before). A PDF can only be uploaded
once the book says why the club may share it (public domain, permission, or our own text)."""
from datetime import date, timedelta
from urllib.parse import urlparse

from flask import render_template, request, redirect, url_for, flash, abort, current_app
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import (Book, BookPart, BookVote, BOOK_LEVELS, BOOK_KINDS, BOOK_STATUSES, BOOK_RIGHTS, VOTE_MAX,
                      SUPER_ADMIN, ADMIN, TRAINER)
from ..storage import collect_keys, delete_keys, r2_configured
from .routes import bp, _confirm

ALL_STAFF = (SUPER_ADMIN, ADMIN, TRAINER)


def _clean_url(value):
    value = (value or "").strip()[:500]
    if not value:
        return None
    u = urlparse(value)
    return value if u.scheme in ("http", "https") and u.netloc else None


def _date(value):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _int(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


@bp.route("/book-club", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def books():
    if request.method == "POST":
        _confirm()
        book = _save_book(Book(created_by_id=current_user.id))
        if book is None:
            return redirect(url_for("admin.books"))
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.book_edit", book_id=book.id) if not book.is_short else url_for("admin.books"))
    rows = Book.query.order_by(Book.kind, Book.status, Book.level, Book.position, Book.id).all()
    return render_template("admin/books.html", books=[b for b in rows if not b.is_short],
                           shorts=[b for b in rows if b.is_short], edit=None, **_choices())


def _choices():
    return dict(levels=BOOK_LEVELS, kinds=BOOK_KINDS, statuses=BOOK_STATUSES, rights_list=BOOK_RIGHTS,
                r2=r2_configured(), confirm=ConfirmForm())


def _save_book(book):
    """Fill a book from the form. Returns the saved book, or None (with a message) when something is missing."""
    f = request.form
    kind = f.get("kind") if f.get("kind") in BOOK_KINDS else "book"
    title = (f.get("title") or "").strip()[:200]
    body = (f.get("body") or "").strip()
    if f.get("level") not in BOOK_LEVELS or not title or (kind == "short" and not body):
        flash(t("v.required"), "error")
        return None
    rights = f.get("rights") if f.get("rights") in BOOK_RIGHTS else None
    if rights and not f.get("rights_ok"):
        flash(t("club.rights_confirm_needed"), "error")
        return None
    book.kind, book.title, book.level = kind, title, f["level"]
    book.author = (f.get("author") or "").strip()[:160] or None
    status = f.get("status") if f.get("status") in BOOK_STATUSES else "upcoming"
    if status == "vote" and book.status != "vote" and kind == "book":
        others = Book.query.filter(Book.kind == "book", Book.status == "vote", Book.id != (book.id or 0)).count()
        if others >= VOTE_MAX:
            flash(t("club.vote_full"), "error")
            return None
    book.status = status
    book.summary_en = (f.get("summary_en") or "").strip()[:4000] or None
    book.summary_ar = (f.get("summary_ar") or "").strip()[:4000] or None
    book.body = body or None
    book.glossary = (f.get("glossary") or "").strip() or None
    book.questions = (f.get("questions") or "").strip() or None
    book.rights = rights
    book.rights_note = (f.get("rights_note") or "").strip()[:300] or None
    book.external_url = _clean_url(f.get("external_url"))
    book.allow_download = bool(f.get("allow_download"))
    book.position = f.get("position", type=int) or 0
    book.is_published = bool(f.get("is_published"))
    db.session.add(book)
    db.session.commit()
    return book


@bp.route("/book-club/<int:book_id>", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def book_edit(book_id):
    book = db.get_or_404(Book, book_id)
    if request.method == "POST":
        _confirm()
        action = request.form.get("action", "save")
        if action == "delete":
            keys = collect_keys(book.files)
            db.session.delete(book)
            db.session.commit()
            delete_keys(keys)
            flash(t("flash.deleted"), "info")
            return redirect(url_for("admin.books"))
        if action == "save":
            if _save_book(book):
                flash(t("flash.saved"), "success")
        elif action == "delete_pdf":
            keys = collect_keys(book.files)
            for lf in list(book.files):
                db.session.delete(lf)
            db.session.commit()
            delete_keys(keys)
            flash(t("flash.deleted"), "info")
        elif action == "start" and book.kind == "book":
            _start(book)
        elif action in ("part", "part_delete"):
            _save_part(book, action)
        elif action == "split":
            _split(book)
        else:
            abort(400)
        return redirect(url_for("admin.book_edit", book_id=book.id) + ("#parts" if action.startswith("part") or action == "split" else ""))
    return render_template("admin/books.html", books=None, shorts=None, edit=book,
                           max_mb=current_app.config["MEDIA_MAX_MB"], pdf=book.pdf(ready_only=False), **_choices())


def _save_part(book, action):
    f = request.form
    part = db.session.get(BookPart, f.get("part_id", type=int)) if f.get("part_id") else None
    if part and part.book_id != book.id:
        abort(404)
    if action == "part_delete":
        if part:
            db.session.delete(part)
            db.session.commit()
            flash(t("flash.deleted"), "info")
        return
    title = (f.get("title") or "").strip()[:200]
    if not title:
        flash(t("v.required"), "error")
        return
    if not part:
        part = BookPart(book_id=book.id, position=max([p.position for p in book.parts] or [0]) + 1)
    part.title = title
    part.start_page, part.end_page = _int(f.get("start_page")), _int(f.get("end_page"))
    part.read_by = _date(f.get("read_by"))
    part.questions = (f.get("questions") or "").strip() or None
    db.session.add(part)
    db.session.commit()
    # keep the schedule in date order, undated parts last
    for n, p in enumerate(sorted(book.parts, key=lambda p: (p.read_by or date.max, p.position)), start=1):
        p.position = n
    db.session.commit()
    flash(t("flash.saved"), "success")


def _split(book):
    """Quick schedule: split the pages into N equal parts, one per week from a start date."""
    f = request.form
    weeks = min(max(f.get("weeks", type=int) or 0, 1), 52)
    first = _date(f.get("first_date"))
    pdf = book.pdf()
    pages = _int(f.get("pages")) or (pdf.pages if pdf else None)
    if not first or not pages:
        flash(t("club.split_needs"), "error")
        return
    for p in list(book.parts):
        db.session.delete(p)
    size = -(-pages // weeks)
    for i in range(weeks):
        start, end = i * size + 1, min((i + 1) * size, pages)
        if start > pages:
            break
        db.session.add(BookPart(book_id=book.id, position=i + 1, title=f"Week {i + 1} · pages {start}–{end}",
                                start_page=start, end_page=end, read_by=first + timedelta(weeks=i)))
    db.session.commit()
    flash(t("flash.saved"), "success")


def _start(book):
    """The vote is decided: this book becomes the club's book. The one being read moves to "finished",
    the other candidate goes back to the list, and the votes are cleared for the next round."""
    for b in Book.query.filter(Book.kind == "book", Book.id != book.id, Book.status.in_(("reading", "vote"))):
        b.status = "finished" if b.status == "reading" else "upcoming"
    book.status, book.is_published = "reading", True
    BookVote.query.delete()
    db.session.commit()
    flash(t("club.started"), "success")
