import secrets
from collections import OrderedDict
from datetime import datetime, timedelta, date
from urllib.parse import quote

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from sqlalchemy.orm import selectinload

from ..decorators import member_access_required, role_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t, get_locale
from ..models import (Batch, Program, Event, EventRSVP, SavedEvent, EventTemplate, PracticeRoom, RoomMember, Session, TOPIC_CATEGORIES, LEVELS, EVENT_TYPES, EVENT_MINUTES,
                      SUPER_ADMIN, ADMIN)
from ..models.base import utcnow
from ..services import notify
from ..wheel.service import SPLIT_SIZES, split_default, split_from_form
from .audience import batch_choices, batch_from_form, invited, seats_for
from .exclusive import (MAX_SLOTS, access_from_form, badge, batch_names, batch_only, can_attend, is_teacher, lock_reason,
                        locked_for, note_for, paid_only, save_slots, seat_waiting, slots)
from .invites import book, cancelled, decline, invite as send_invites, panel as invite_panel, waiting
from .own_trainer import MAX_ROWS, host_batches, host_choices, save_host_batches, unlinked_batches
from .edit import add_dates, apply_template, can_repeat, cancel, move, template_values, update_details
from .timing import (SUDAN_OFFSET, clock, member_offset, parse_offset, to_local, to_utc, offset_label, time_of_day, weekly_dates,
                     TIMES_OF_DAY)

bp = Blueprint("events", __name__)

# Category chips on the events page. Speaking events are split by length, like "15-30 min" and "45+ min".
# Book Club reading/discussion sessions belong to Tower 3 (community): they are listed on the Book Club pages, not here.
CHIPS = ["new_member", "speak_short", "listening", "study", "speak_long", "coach", "club"]
# A light picture per type (all a few KB, so cards stay fast on slow networks).
TYPE_PHOTO = {"speaking": "photo-speak", "study": "arch-desk", "new_member": "arch-flowers", "coach": "arch-vase",
              "book_club": "arch-ivy", "club": "photo-connect", "listening": "arch-euca"}
DAYS_AHEAD = 90
STRIP_DAYS = 14


def chip_match(ev, chip):
    if chip == "speak_short":
        return ev.event_type == "speaking" and (ev.duration_minutes or 45) <= 30
    if chip == "speak_long":
        return ev.event_type == "speaking" and (ev.duration_minutes or 45) >= 45
    return ev.event_type == chip


def ftime(local_dt, lang=None):
    """12-hour clock: 6:30 PM / 6:30 م."""
    return clock(local_dt, lang or get_locale())


def fday(d):
    """Wednesday, 16 Dec 2026 (or the Arabic equivalent)."""
    from ..i18n import format_date
    return f"{t('day.' + str(d.weekday()))}، {format_date(d)}" if get_locale() == "ar" else f"{t('day.' + str(d.weekday()))}, {format_date(d)}"


def helpers(off):
    return dict(off=off, tz_label=offset_label(off), local=lambda dt: to_local(dt, off), ftime=ftime, fday=fday,
                type_photo=lambda ev: TYPE_PHOTO.get(ev.event_type, "photo-speak"),
                badge=badge, can_set_access=is_teacher(current_user),
                split_sizes=SPLIT_SIZES, split_default=split_default())


@bp.before_request
def _tower_sessions():
    """A tower challenge's session has no event page: its members see it in the challenge, and the team edits it there."""
    event_id = (request.view_args or {}).get("event_id")
    ev = db.session.get(Event, event_id) if event_id else None
    if ev is None or not ev.tower_card_id:
        return None
    if current_user.is_authenticated and request.endpoint in ("events.edit", "events.delete") and current_user.is_staff:
        return redirect(url_for("admin.tower_card", card_id=ev.tower_card_id))
    if locked_for(ev, current_user):
        flash(t("tch.locked"), "info")
        return redirect(url_for("events.index"))
    return redirect(url_for("member.tower_challenge", challenge_id=ev.tower_card.challenge_id, track=ev.tower_card.track,
                            _anchor=f"card-{ev.tower_card_id}"))


def _safe_next(default):
    nxt = request.form.get("next") or request.args.get("next")
    return nxt if nxt and nxt.startswith("/") and not nxt.startswith("//") else default


@bp.route("/")
def index():
    from ..community.hall import may_announce
    off = member_offset()
    now = utcnow()
    tab = request.args.get("tab") if request.args.get("tab") in ("mine", "featured") else "all"
    chip = request.args.get("type") if request.args.get("type") in CHIPS else None
    level = request.args.get("level") if request.args.get("level") in LEVELS else None
    topic = request.args.get("topic") if request.args.get("topic") in TOPIC_CATEGORIES else None
    tods = [x for x in request.args.getlist("tod") if x in TIMES_OF_DAY]
    try:
        day = date.fromisoformat(request.args.get("day", ""))
    except ValueError:
        day = None

    events = (Event.query.options(selectinload(Event.rsvps).selectinload(EventRSVP.user), selectinload(Event.creator))
              .filter(Event.is_published.is_(True), Event.starts_at >= now - timedelta(hours=4),
                      Event.starts_at <= now + timedelta(days=DAYS_AHEAD), Event.tower_card_id.is_(None))
              .order_by(Event.starts_at).all())
    events = [e for e in events if e.ends_at >= now and not e.book_id and e.event_type != "book_club"]

    going, saved, asked = set(), set(), {}
    if current_user.is_authenticated:
        going = {r.event_id for r in EventRSVP.query.filter_by(user_id=current_user.id)}
        saved = {s.event_id for s in SavedEvent.query.filter_by(user_id=current_user.id)}
        asked = {k: v for k, v in waiting(current_user, [e.id for e in events]).items() if k not in going}
    if tab == "mine":
        uid = current_user.id if current_user.is_authenticated else None
        events = [e for e in events if e.id in going or e.id in saved or e.id in asked or e.created_by_id == uid]
    elif tab == "featured":
        events = [e for e in events if e.is_featured or e.kind == "official"]
    if chip:
        events = [e for e in events if chip_match(e, chip)]
    if level:
        events = [e for e in events if not e.level or e.level == level]
    if topic:
        events = [e for e in events if e.category == topic]
    if tods:
        events = [e for e in events if time_of_day(to_local(e.starts_at, off)) in tods]

    today = to_local(now, off).date()
    counts = {}
    for e in events:
        d = to_local(e.starts_at, off).date()
        counts[d] = counts.get(d, 0) + 1
    strip = [(today + timedelta(days=i), counts.get(today + timedelta(days=i), 0)) for i in range(STRIP_DAYS)]
    if day:
        events = [e for e in events if to_local(e.starts_at, off).date() == day]
    groups = OrderedDict()
    for e in events:
        groups.setdefault(to_local(e.starts_at, off).date(), []).append(e)

    state = {"tab": None if tab == "all" else tab, "type": chip, "level": level, "topic": topic, "tod": tods,
             "day": day.isoformat() if day else None}

    def link(**over):
        args = dict(state)
        args.update(over)
        return url_for("events.index", **{k: v for k, v in args.items() if v})

    def tod_link(x):
        return link(tod=[y for y in tods if y != x] if x in tods else tods + [x])

    sessions = []
    if tab == "all" and not chip:
        sessions = Session.query.filter(Session.starts_at > now).order_by(Session.starts_at).limit(5).all()
    from ..wheel.service import topic_now
    return render_template("events/index.html", topic_now=topic_now(), groups=groups, sessions=sessions, tab=tab, chip=chip, chips=CHIPS,
                           level=level, topic=topic, tods=tods, times_of_day=TIMES_OF_DAY, day=day, today=today, strip=strip,
                           going=going, saved=saved, asked=asked, link=link, tod_link=tod_link, filtered=bool(chip or level or topic or tods or day),
                           categories=TOPIC_CATEGORIES, levels=LEVELS, event_types=EVENT_TYPES,
                           event_minutes=EVENT_MINUTES, batches=batch_choices(), confirm=ConfirmForm(),
                           can_announce=current_user.is_authenticated and may_announce(current_user), **helpers(off))


def _book_for_event(form):
    """A Book Club discussion: the (published, full) book and optional part named in the form, or (None, None)."""
    from ..models import Book, BookPart
    book = db.session.get(Book, form.get("book_id", type=int)) if form.get("book_id") else None
    if not book or not book.is_published or book.is_short:
        return None, None
    part = db.session.get(BookPart, form.get("book_part_id", type=int)) if form.get("book_part_id") else None
    return book, (part if part and part.book_id == book.id else None)


def _repeat_from_form(f):
    """(weekdays, last date or None) from the weekly repeat fields."""
    days = sorted({int(d) for d in f.getlist("repeat_days") if d.isdigit() and 0 <= int(d) <= 6})
    try:
        return days, date.fromisoformat(f.get("repeat_until", ""))
    except ValueError:
        return days, None


@bp.route("/new", methods=["POST"])
@member_access_required
@limiter.limit("6 per hour")
def new():
    if not ConfirmForm().validate_on_submit():
        abort(400)
    f = request.form
    off = parse_offset(f.get("tzo"))
    off = member_offset() if off is None else off
    title = (f.get("title") or "").strip()[:160]
    try:
        local_start = datetime.strptime(f.get("starts_at", ""), "%Y-%m-%dT%H:%M")
    except ValueError:
        local_start = None
    starts = to_utc(local_start, off) if local_start else None
    book, part = _book_for_event(f)
    back = url_for("bookclub.book", book_id=book.id) + "#sessions" if book else url_for("events.index")
    if book and len(title) < 3:
        title = (f"Book Club: {book.title}" + (f" · {part.title}" if part else ""))[:160]
    if len(title) < 3 or not starts or starts < utcnow() - timedelta(minutes=5):
        flash(t("events.invalid"), "error")
        return redirect(back)
    kind = "official" if f.get("kind") == "official" and current_user.is_staff else "practice"
    is_public = bool(f.get("is_public")) and current_user.is_staff
    featured = bool(f.get("is_featured")) and current_user.is_staff
    etype = f.get("event_type") if f.get("event_type") in EVENT_TYPES else "speaking"
    if etype in ("coach", "club") and not current_user.is_staff:
        etype = "speaking"
    if book:
        etype = "book_club"
    level = f.get("level") if f.get("level") in LEVELS else None
    batch_id = batch_from_form(f)
    capacity = seats_for(batch_id, min(max(f.get("capacity", type=int) or 8, 2), 50))
    duration = min(max(f.get("duration", type=int) or 45, 15), 180)
    category = f.get("category") if f.get("category") in TOPIC_CATEGORIES else None
    description = (f.get("description") or "").strip()[:2000]

    days, until = _repeat_from_form(f)
    starts_local = [local_start]
    series = None
    if days and until and until > local_start.date():
        until = min(until, local_start.date() + timedelta(weeks=12))
        starts_local = weekly_dates(local_start, days, until)
        series = secrets.token_hex(6) if len(starts_local) > 1 else None
    elif days or until:   # half filled in: say so, or she thinks the whole month is scheduled
        flash(t("events.repeat_missing"), "error")

    first, rooms = None, []
    for ls in starts_local:
        # the event's room closes by itself 30 minutes after the planned end
        room = PracticeRoom(title=title, level=level, capacity=capacity, host_id=current_user.id,
                            duration_minutes=duration, ends_at=to_utc(ls, off) + timedelta(minutes=duration + 30))
        db.session.add(room)
        db.session.flush()
        ev = Event(kind=kind, title=title, description=description, category=category, level=level,
                   starts_at=to_utc(ls, off), duration_minutes=duration, capacity=capacity,
                   created_by_id=current_user.id, room_id=room.id, is_public=is_public, event_type=etype,
                   book_id=book.id if book else None, book_part_id=part.id if part else None,
                   batch_id=batch_id, access=access_from_form(f, current_user), split_size=split_from_form(f), is_featured=featured or kind == "official", series_id=series,
                   repeat_days=",".join(map(str, days)) if series else None, repeat_until=until if series else None)
        db.session.add(ev)
        db.session.flush()
        db.session.add(EventRSVP(event_id=ev.id, user_id=current_user.id))
        first = first or ev
        rooms.append(room)
    if f.get("announce"):
        from ..community.hall import announce_new
        announce_new(first)
    db.session.commit()
    from ..practice.files import attach_from_form
    attach_from_form(rooms)
    flash(t("events.created"), "success")
    if batch_only(first):
        flash(t("paidev.locked_batch", batch=batch_names(first.created_by_id)), "info")
    elif paid_only(first):
        flash(t("paidev.made"), "info")
    return redirect(url_for("events.detail", event_id=first.id))


@bp.route("/<int:event_id>")
def detail(event_id):
    ev = db.get_or_404(Event, event_id)
    if not ev.is_published and not (current_user.is_authenticated and (current_user.is_staff or ev.created_by_id == current_user.id)):
        abort(404)
    off = member_offset()
    now = utcnow()
    going = current_user.is_authenticated and any(r.user_id == current_user.id for r in ev.rsvps)
    is_invited = invited(ev, current_user)
    saved = current_user.is_authenticated and any(s.user_id == current_user.id for s in ev.saves)
    room_open = ev.starts_at - timedelta(minutes=15) <= now <= ev.starts_at + timedelta(minutes=ev.duration_minutes + 30)
    is_owner = current_user.is_authenticated and (ev.created_by_id == current_user.id or current_user.is_staff)
    link = url_for("events.detail", event_id=ev.id, _external=True)
    fmt = "%Y%m%dT%H%M%SZ"
    title = f"{ev.title} · Girls' Castle"
    cal = {
        "google": ("https://calendar.google.com/calendar/render?action=TEMPLATE&text=" + quote(title)
                   + f"&dates={ev.starts_at.strftime(fmt)}/{ev.ends_at.strftime(fmt)}&details=" + quote(link)),
        "outlook": ("https://outlook.live.com/calendar/0/deeplink/compose?path=%2Fcalendar%2Faction%2Fcompose&rru=addevent&subject="
                    + quote(title) + "&startdt=" + quote(ev.starts_at.strftime("%Y-%m-%dT%H:%M:%SZ"))
                    + "&enddt=" + quote(ev.ends_at.strftime("%Y-%m-%dT%H:%M:%SZ")) + "&body=" + quote(link)),
        "ics": url_for("member.event_ics", event_id=ev.id),
    }
    series_left = 0
    if ev.series_id:
        series_left = Event.query.filter(Event.series_id == ev.series_id, Event.starts_at >= ev.starts_at).count()
    attendees = [r.user for r in ev.rsvps]
    from ..community.hall import event_link
    from ..practice.files import panel
    host_first = sorted(attendees, key=lambda u: u.id != ev.created_by_id)
    why = lock_reason(ev, current_user)
    from ..wheel.service import shown_in, topic_now
    wheel = topic_now() if ev.room and not why and ev.ends_at >= now and shown_in(ev.room) else None
    return render_template("events/detail.html", ev=ev, topic_now=wheel, going=going, is_invited=is_invited, locked=bool(why),
                           lock=note_for(why, ev.creator) if why else None,
                           needs_membership=not why and current_user.is_authenticated and not can_attend(ev, current_user),
                           waiting=seat_waiting(current_user), saved=saved, room_open=room_open or is_owner,
                           is_owner=is_owner, confirm=ConfirmForm(), cal=cal, share_url=link, attendees=host_first,
                           series_left=series_left, show_calendar=going and request.args.get("added") == "1",
                           ended=ev.ends_at < now, fp=panel(ev.room) if ev.room else None, hall=event_link(ev),
                           invites=invite_panel(ev, current_user) if current_user.is_authenticated else None,
                           asked_by=waiting(current_user, [ev.id]).get(ev.id, []) if current_user.is_authenticated and not going else [],
                           **helpers(off))


@bp.route("/<int:event_id>/rsvp", methods=["POST"])
@login_required
def rsvp(event_id):
    ev = db.get_or_404(Event, event_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    action = request.form.get("action")  # join | cancel; empty keeps the old toggle behaviour
    existing = EventRSVP.query.filter_by(event_id=ev.id, user_id=current_user.id).first()
    why = None if existing else lock_reason(ev, current_user)
    if why:
        flash(t({"batch": "paidev.locked_batch", "trainer": "paidev.locked_trainer"}.get(why, "paidev.locked"),
                batch=batch_names(ev.created_by_id)), "info")
        return redirect(url_for("events.detail", event_id=ev.id) + "#paid-only")
    if not existing and not can_attend(ev, current_user):
        flash(t("membership.locked_event"), "info")
        return redirect(url_for("main.membership"))
    added = False
    if existing and action != "join":
        db.session.delete(existing)
        RoomMember.query.filter_by(room_id=ev.room_id, user_id=current_user.id).delete()
        cancelled(ev, current_user)
        flash(t("events.cancelled"), "info")
    elif existing or action == "cancel":
        pass
    else:
        done = book(ev, current_user)
        added = done == "ok"
        flash(t({"ok": "events.joined", "full": "events.full"}.get(done, "events.ended")),
              {"ok": "success", "full": "error"}.get(done, "info"))
    db.session.commit()
    if added:
        return redirect(url_for("events.detail", event_id=ev.id, added=1) + "#add-calendar")
    return redirect(url_for("events.detail", event_id=ev.id))


@bp.route("/<int:event_id>/invite", methods=["POST"])
@login_required
@limiter.limit("30 per hour")
def invite(event_id):
    """Invite companions to this event (invites.py)."""
    ev = db.get_or_404(Event, event_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    ids = {int(x) for x in request.form.getlist("friend") if x.isdigit()}
    n = send_invites(ev, current_user, ids) if ids else 0
    db.session.commit()
    flash(t("evi.sent", n=n) if n else t("evi.pick" if not ids else "evi.none_sent"), "success" if n else "info")
    return redirect(url_for("events.detail", event_id=ev.id, _anchor="invite"))


@bp.route("/<int:event_id>/invite/decline", methods=["POST"])
@login_required
def invite_decline(event_id):
    ev = db.get_or_404(Event, event_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    if decline(ev, current_user):
        db.session.commit()
        flash(t("evi.declined"), "info")
    return redirect(url_for("events.detail", event_id=ev.id))


@bp.route("/<int:event_id>/save", methods=["POST"])
@login_required
def save(event_id):
    ev = db.get_or_404(Event, event_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    existing = SavedEvent.query.filter_by(event_id=ev.id, user_id=current_user.id).first()
    if existing:
        db.session.delete(existing)
        flash(t("events.unsaved"), "info")
    else:
        db.session.add(SavedEvent(event_id=ev.id, user_id=current_user.id))
        flash(t("events.saved"), "success")
    db.session.commit()
    return redirect(_safe_next(url_for("events.detail", event_id=ev.id)))


@bp.route("/<int:event_id>/feature", methods=["POST"])
@login_required
def feature(event_id):
    ev = db.get_or_404(Event, event_id)
    if not current_user.is_staff or not ConfirmForm().validate_on_submit():
        abort(403)
    ev.is_featured = not ev.is_featured
    db.session.commit()
    return redirect(url_for("events.detail", event_id=ev.id))


def _can_edit(ev):
    return ev.created_by_id == current_user.id or current_user.is_staff


def _this_and_next(ev):
    """The event with the later dates of its weekly series (only itself when it does not repeat)."""
    if not ev.series_id:
        return [ev]
    return Event.query.filter(Event.series_id == ev.series_id, Event.starts_at >= ev.starts_at).order_by(Event.starts_at).all()


@bp.route("/<int:event_id>/edit", methods=["GET", "POST"])
@login_required
def edit(event_id):
    """Change a scheduled event, alone or with the next dates of its series. Members who booked are told when the
    time or the length changes."""
    ev = db.get_or_404(Event, event_id)
    if not _can_edit(ev):
        abort(403)
    now = utcnow()
    if ev.ends_at < now:
        flash(t("events.ended"), "info")
        return redirect(url_for("events.detail", event_id=ev.id))
    off = member_offset()
    if request.method == "GET":
        return render_template("events/edit.html", ev=ev, series_left=len(_this_and_next(ev)),
                               can_repeat=can_repeat(ev, current_user), categories=TOPIC_CATEGORIES,
                               levels=LEVELS, event_types=EVENT_TYPES, event_minutes=EVENT_MINUTES,
                               can_templates=current_user.is_staff, batches=batch_choices(ev.batch), confirm=ConfirmForm(), **helpers(off))
    if not ConfirmForm().validate_on_submit():
        abort(400)
    f = request.form
    form_off = parse_offset(f.get("tzo"))
    off = off if form_off is None else form_off
    title = (f.get("title") or "").strip()[:160]
    try:
        starts = to_utc(datetime.strptime(f.get("starts_at", ""), "%Y-%m-%dT%H:%M"), off)
    except ValueError:
        starts = None
    if starts == ev.starts_at.replace(second=0, microsecond=0):
        starts = ev.starts_at          # untouched: an event that already started can still be edited
    duration = min(max(f.get("duration", type=int) or ev.duration_minutes, min(15, ev.duration_minutes)), 180)
    if (len(title) < 3 or not starts or starts + timedelta(minutes=duration) <= now
            or (starts != ev.starts_at and starts < now - timedelta(minutes=5))):
        flash(t("events.invalid"), "error")
        return redirect(url_for("events.edit", event_id=ev.id))

    values = {"title": title, "description": (f.get("description") or "").strip()[:2000],
              "category": f.get("category") if f.get("category") in TOPIC_CATEGORIES else None,
              "level": f.get("level") if f.get("level") in LEVELS else None,
              "batch_id": batch_from_form(f, ev.batch), "access": access_from_form(f, current_user, ev.access),
              "split_size": split_from_form(f, ev.split_size)}
    values["capacity"] = seats_for(values["batch_id"], min(max(f.get("capacity", type=int) or ev.capacity, 2), 50))
    etype = f.get("event_type")
    if not ev.book_id and etype in EVENT_TYPES and (current_user.is_staff or etype not in ("coach", "club")):
        values["event_type"] = etype
    if current_user.is_staff:
        values.update(kind="official" if f.get("kind") == "official" else "practice",
                      is_featured=bool(f.get("is_featured")), is_public=bool(f.get("is_public")))

    repeat_days, until = _repeat_from_form(f)
    had_days = ev.repeat_day_list() if ev.series_id else []
    repeat_changed = can_repeat(ev, current_user) and (repeat_days, until) != (had_days, ev.repeat_until if ev.series_id else None)
    targets = _this_and_next(ev) if f.get("scope") == "series" else [ev]
    shift = starts - ev.starts_at
    days = (to_local(starts, off).date() - to_local(ev.starts_at, off).date()).days
    for e in targets:
        update_details(e, values)
        if len(targets) > 1 and days:   # the whole series moved to other weekdays
            e.repeat_days = ",".join(map(str, sorted((d + days) % 7 for d in e.repeat_day_list())))
            e.repeat_until = e.repeat_until + timedelta(days=days) if e.repeat_until else None
        move(e, e.starts_at + shift, duration, by_id=current_user.id, now=now)
    added = []
    if repeat_changed:
        if repeat_days == had_days:   # only the last date changed: keep the days as they are after a move
            repeat_days = ev.repeat_day_list()
        if repeat_days and until and until > to_local(ev.starts_at, off).date():
            added = add_dates(ev, repeat_days, until, off)
            flash(t("events.repeat_added", n=len(added)) if added else t("events.repeat_none"), "success" if added else "info")
        else:
            flash(t("events.repeat_missing"), "error")
    db.session.commit()
    from ..practice.files import attach_from_form
    attach_from_form([e.room for e in targets + added])
    flash(t("events.updated_n", n=len(targets)) if len(targets) > 1 else t("events.updated"), "success")
    return redirect(url_for("events.detail", event_id=ev.id))


@bp.route("/<int:event_id>/delete", methods=["POST"])
@login_required
def delete(event_id):
    ev = db.get_or_404(Event, event_id)
    if not _can_edit(ev) or not ConfirmForm().validate_on_submit():
        abort(403)
    series = request.form.get("scope") == "series"
    tpl = db.session.get(EventTemplate, ev.template_id) if series and ev.template_id else None
    keys = []
    for e in _this_and_next(ev) if series else [ev]:
        keys += cancel(e, by_id=current_user.id)
    if tpl:   # "this and the next dates" also means the ones the template has not made yet
        tpl.is_active = False
    db.session.commit()
    from ..practice.files import free
    free(keys)
    flash(t("evtpl.stopped") if tpl else t("flash.deleted"), "info")
    return redirect(url_for("events.index"))


# ---------------------------------------------------------------- staff: daily short-event templates
@bp.route("/templates", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def templates():
    from .generate import generate, load_starters
    if request.method == "POST":
        if not ConfirmForm().validate_on_submit():
            abort(400)
        f = request.form
        action = f.get("action")
        tpl = db.session.get(EventTemplate, f.get("tpl_id", type=int)) if f.get("tpl_id") else None
        if action == "generate":
            flash(t("evtpl.generated", n=generate(min(max(f.get("days", type=int) or 7, 1), 14))), "success")
        elif action == "starters":
            flash(t("evtpl.starters_added", n=load_starters(current_user.id)), "success")
        elif action == "toggle" and tpl:
            tpl.is_active = not tpl.is_active
            db.session.commit()
        elif action == "delete" and tpl:
            db.session.delete(tpl)
            db.session.commit()
            flash(t("flash.deleted"), "info")
        elif action == "save":
            title = (f.get("title") or "").strip()[:160]
            hhmm = f.get("local_time") or ""
            days = sorted({int(d) for d in f.getlist("weekdays") if d.isdigit() and 0 <= int(d) <= 6})
            try:
                datetime.strptime(hhmm, "%H:%M")
            except ValueError:
                hhmm = None
            if len(title) < 3 or not hhmm or not days:
                flash(t("evtpl.invalid"), "error")
                return redirect(url_for("events.templates"))
            before = template_values(tpl) if tpl else None
            tpl = tpl or EventTemplate(host_id=current_user.id)
            tpl.title = title
            tpl.description = (f.get("description") or "").strip()[:2000]
            tpl.event_type = f.get("event_type") if f.get("event_type") in EVENT_TYPES else "speaking"
            tpl.category = f.get("category") if f.get("category") in TOPIC_CATEGORIES else None
            tpl.level = f.get("level") if f.get("level") in LEVELS else None
            tpl.local_time = hhmm
            tpl.weekdays = ",".join(map(str, days))
            tpl.duration_minutes = min(max(f.get("duration", type=int) or 20, 10), 120)
            tpl.capacity = min(max(f.get("capacity", type=int) or 8, 2), 50)
            tpl.batch_id = batch_from_form(f, tpl.batch)
            tpl.access = access_from_form(f, current_user, tpl.access)
            tpl.split_size = split_from_form(f, tpl.split_size)
            tpl.is_active = bool(f.get("is_active"))
            db.session.add(tpl)
            n = apply_template(tpl, before, by_id=current_user.id) if before and f.get("apply_upcoming") else 0
            db.session.commit()
            flash(t("evtpl.saved") + (" " + t("evtpl.applied", n=n) if n else ""), "success")
        return redirect(url_for("events.templates"))
    edit = db.session.get(EventTemplate, request.args.get("edit", type=int)) if request.args.get("edit") else None
    items = EventTemplate.query.order_by(EventTemplate.is_active.desc(), EventTemplate.local_time).all()
    upcoming = {tid: n for tid, n in db.session.query(Event.template_id, db.func.count(Event.id))
                .filter(Event.template_id.isnot(None), Event.starts_at >= utcnow()).group_by(Event.template_id)}
    return render_template("events/templates.html", items=items, edit=edit, upcoming=upcoming, event_types=EVENT_TYPES,
                           categories=TOPIC_CATEGORIES, levels=LEVELS, batches=batch_choices(edit.batch if edit else None), can_set_access=True,
                           split_sizes=SPLIT_SIZES, split_default=split_default(), confirm=ConfirmForm())


# ---------------------------------------------------------------- staff: weekly sessions for paid-course students only
@bp.route("/exclusive", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def exclusive():
    if request.method == "POST":
        if not ConfirmForm().validate_on_submit():
            abort(400)
        f = request.form
        if f.get("form") == "hosts":
            save_host_batches([(f.get(f"host{i}", type=int), f.get(f"batch{i}", type=int)) for i in range(MAX_ROWS)])
            db.session.commit()
            flash(t("flash.saved"), "success")
            return redirect(url_for("events.exclusive") + "#hosts")
        save_slots([(f.get(f"day{i}"), f.get(f"time{i}") or "", f.get(f"on{i}")) for i in range(MAX_SLOTS)])
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("events.exclusive"))
    now = utcnow()
    upcoming = [e for e in Event.query.filter(Event.is_published.is_(True), Event.starts_at >= now - timedelta(hours=4),
                                              Event.starts_at <= now + timedelta(days=DAYS_AHEAD)).order_by(Event.starts_at)
                if e.ends_at >= now and paid_only(e)]
    rows = slots()
    return render_template("events/exclusive.html", slots=rows, blank=range(len(rows), min(len(rows) + 1, MAX_SLOTS)),
                           hosts=host_batches(), host_blank=range(len(host_batches()), min(len(host_batches()) + 1, MAX_ROWS)),
                           host_choices=host_choices(), all_batches=Batch.query.join(Program).filter(Program.tower != 2)
                           .order_by(Batch.start_date.desc()).all(), unlinked=unlinked_batches(),
                           upcoming=upcoming, confirm=ConfirmForm(), **helpers(SUDAN_OFFSET))
