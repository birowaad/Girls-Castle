from datetime import datetime, timedelta

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Event, EventRSVP, PracticeRoom, RoomMember, Session, TOPIC_CATEGORIES, LEVELS
from ..models.base import utcnow
from ..services import notify

bp = Blueprint("events", __name__)


@bp.route("/")
def index():
    now = utcnow()
    kind = request.args.get("kind")
    q = Event.query.filter(Event.is_published.is_(True), Event.starts_at >= now - timedelta(hours=2))
    if kind in ("practice", "official"):
        q = q.filter_by(kind=kind)
    events = q.order_by(Event.starts_at).all()
    sessions = Session.query.filter(Session.starts_at > now).order_by(Session.starts_at).limit(5).all()
    mine = set()
    if current_user.is_authenticated:
        mine = {r.event_id for r in EventRSVP.query.filter_by(user_id=current_user.id)}
    return render_template("events/index.html", events=events, sessions=sessions, kind=kind, mine=mine,
                           categories=TOPIC_CATEGORIES, levels=LEVELS, confirm=ConfirmForm())


def _book_for_event(form):
    """A Book Club discussion: the (published, full) book and optional part named in the form, or (None, None)."""
    from ..models import Book, BookPart
    book = db.session.get(Book, form.get("book_id", type=int)) if form.get("book_id") else None
    if not book or not book.is_published or book.is_short:
        return None, None
    part = db.session.get(BookPart, form.get("book_part_id", type=int)) if form.get("book_part_id") else None
    return book, (part if part and part.book_id == book.id else None)


@bp.route("/new", methods=["POST"])
@member_access_required
@limiter.limit("6 per hour")
def new():
    if not ConfirmForm().validate_on_submit():
        abort(400)
    f = request.form
    title = (f.get("title") or "").strip()[:160]
    try:
        starts = datetime.strptime(f.get("starts_at", ""), "%Y-%m-%dT%H:%M")
    except ValueError:
        starts = None
    book, part = _book_for_event(f)
    back = url_for("bookclub.book", book_id=book.id) + "#sessions" if book else url_for("events.index")
    if book and len(title) < 3:
        title = (f"Book Club: {book.title}" + (f" · {part.title}" if part else ""))[:160]
    if len(title) < 3 or not starts or starts < utcnow() - timedelta(minutes=5):
        flash(t("events.invalid"), "error")
        return redirect(back)
    kind = "official" if f.get("kind") == "official" and current_user.is_staff else "practice"
    is_public = bool(f.get("is_public")) and current_user.is_staff
    level = f.get("level") if f.get("level") in LEVELS else None
    capacity = min(max(f.get("capacity", type=int) or 8, 2), 50)
    duration = min(max(f.get("duration", type=int) or 45, 15), 180)
    # the event's room closes by itself 30 minutes after the planned end
    room = PracticeRoom(title=title, level=level, capacity=capacity, host_id=current_user.id,
                        duration_minutes=duration, ends_at=starts + timedelta(minutes=duration + 30))
    db.session.add(room)
    db.session.flush()
    ev = Event(kind=kind, title=title, description=(f.get("description") or "").strip()[:2000],
               category=f.get("category") if f.get("category") in TOPIC_CATEGORIES else None, level=level,
               starts_at=starts, duration_minutes=duration,
               capacity=capacity, created_by_id=current_user.id, room_id=room.id, is_public=is_public,
               book_id=book.id if book else None, book_part_id=part.id if part else None)
    db.session.add(ev)
    db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=current_user.id))
    db.session.commit()
    flash(t("events.created"), "success")
    return redirect(url_for("events.detail", event_id=ev.id))


@bp.route("/<int:event_id>")
def detail(event_id):
    ev = db.get_or_404(Event, event_id)
    if not ev.is_published and not (current_user.is_authenticated and (current_user.is_staff or ev.created_by_id == current_user.id)):
        abort(404)
    now = utcnow()
    going = current_user.is_authenticated and any(r.user_id == current_user.id for r in ev.rsvps)
    room_open = ev.starts_at - timedelta(minutes=15) <= now <= ev.starts_at + timedelta(minutes=ev.duration_minutes + 30)
    is_owner = current_user.is_authenticated and (ev.created_by_id == current_user.id or current_user.is_staff)
    return render_template("events/detail.html", ev=ev, going=going, room_open=room_open or is_owner,
                           is_owner=is_owner, confirm=ConfirmForm())


@bp.route("/<int:event_id>/rsvp", methods=["POST"])
@login_required
def rsvp(event_id):
    ev = db.get_or_404(Event, event_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    existing = EventRSVP.query.filter_by(event_id=ev.id, user_id=current_user.id).first()
    if not existing and not ev.is_public and not current_user.has_full_access:
        flash(t("membership.locked_event"), "info")
        return redirect(url_for("main.membership"))
    if existing:
        db.session.delete(existing)
        RoomMember.query.filter_by(room_id=ev.room_id, user_id=current_user.id).delete()
        flash(t("events.cancelled"), "info")
    elif ev.seats_left() <= 0:
        flash(t("events.full"), "error")
    else:
        db.session.add(EventRSVP(event_id=ev.id, user_id=current_user.id))
        if ev.created_by_id != current_user.id:
            notify(ev.created_by_id, "notif.rsvp", url_for("events.detail", event_id=ev.id),
                   name=current_user.full_name, name_ar=current_user.full_name, title=ev.title, title_ar=ev.title)
        flash(t("events.joined"), "success")
    db.session.commit()
    return redirect(url_for("events.detail", event_id=ev.id))


@bp.route("/<int:event_id>/delete", methods=["POST"])
@login_required
def delete(event_id):
    ev = db.get_or_404(Event, event_id)
    if not (ev.created_by_id == current_user.id or current_user.is_staff) or not ConfirmForm().validate_on_submit():
        abort(403)
    for r in ev.rsvps:
        if r.user_id != current_user.id:
            notify(r.user_id, "notif.event_cancelled", url_for("events.index"), title=ev.title, title_ar=ev.title)
    if ev.room:
        ev.room.is_open = False
    db.session.delete(ev)
    db.session.commit()
    flash(t("flash.deleted"), "info")
    return redirect(url_for("events.index"))
