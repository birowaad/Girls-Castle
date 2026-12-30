"""Changing events that are already scheduled: one event, the rest of its series, or every upcoming event of a template."""
import secrets
from datetime import datetime, timedelta

from flask import url_for

from ..extensions import db
from ..models import CirclePost, Event, EventRSVP, EventTemplate, PracticeRoom, ReminderLog, User
from ..models.base import utcnow
from ..services import notify
from ..telegram.reminders import WINDOWS
from .audience import recipient_ids, seats_for
from .timing import DEFAULT_OFFSET, saved_offset, to_local, to_utc, weekly_dates, when_text

ROOM_FIELDS = ("title", "level", "capacity")   # kept the same on the event's voice room
COPIED_FIELDS = ("kind", "title", "description", "category", "level", "capacity", "is_published", "is_public", "event_type",
                 "is_featured", "book_id", "book_part_id", "program_id", "lesson_id", "batch_id", "access", "split_size")
MAX_NEW_DATES = 36   # added in one go, as in weekly_dates
TEMPLATE_FIELDS = ("title", "description", "event_type", "category", "level", "capacity", "batch_id", "access", "split_size")


def update_details(ev, values):
    """Set the event's own fields (not its time). Seats never drop below the bookings already made."""
    values = dict(values)
    if "capacity" in values:
        values["capacity"] = max(values["capacity"], len(ev.rsvps))
    for field, value in values.items():
        setattr(ev, field, value)
        if ev.room and field in ROOM_FIELDS:
            setattr(ev.room, field, value)


def move(ev, starts, duration, by_id=None, now=None, tell=True):
    """Set the start (UTC) and length, move the room's timer along, and tell the members who booked (and its batch).
    Returns True if anything changed. tell=False: the caller tells them itself."""
    now = now or utcnow()
    new_start = starts != ev.starts_at
    if not new_start and duration == ev.duration_minutes:
        return False
    ev.starts_at, ev.duration_minutes = starts, duration
    room = ev.room
    if room:
        if room.ends_at:   # rooms without a timer stay without one
            room.duration_minutes = duration
            room.ends_at = starts + timedelta(minutes=duration + 30)
            for b in room.breakouts:
                b.ends_at = room.ends_at
        if new_start:
            room.is_open = True
    if new_start:   # a reminder that is due again at the new time must be sent again
        for kind, before, _ in WINDOWS:
            if starts - before > now:
                ReminderLog.query.filter_by(event_id=ev.id, kind=kind).delete()
    for uid in recipient_ids(ev) if tell else ():
        if uid != by_id:
            zone = saved_offset(db.session.get(User, uid))
            notify(uid, "notif.event_moved", url_for("events.detail", event_id=ev.id), title=ev.title, title_ar=ev.title,
                   when=when_text(starts, "en", zone), when_ar=when_text(starts, "ar", zone), n=duration)
    return True


def can_repeat(ev, user):
    """May this event get more weekly dates from its edit page? Events of a daily template and tower challenge
    sessions get their dates elsewhere. Adding dates is scheduling, so it needs the same access as a new event."""
    return bool(user.has_full_access and not ev.template_id and not ev.tower_card_id)


def add_dates(ev, days, until, off):
    """Repeat an existing event on `days` up to `until` (local dates in the zone `off`): copies of it, each with its own
    room and seats, are added after it. The event and its bookings stay as they are and no date is ever removed.
    A date of the series that was cancelled does not come back, and a time the host already has an event at is skipped.
    Returns the new events."""
    first = to_local(ev.starts_at, off)
    until = min(until, first.date() + timedelta(weeks=12))
    had_days = ev.repeat_day_list() if ev.series_id else []
    had_until = ev.repeat_until if ev.series_id else None
    same_series = Event.query.filter(Event.series_id == ev.series_id).all() if ev.series_id else [ev]
    taken = {to_local(e.starts_at, off).date() for e in same_series}
    out = []
    for local in weekly_dates(first, days, until, limit=100)[1:]:
        if local.date() in taken or (local.weekday() in had_days and had_until and local.date() <= had_until):
            continue
        starts = to_utc(local, off)
        if Event.query.filter(Event.starts_at == starts, db.or_(Event.created_by_id == ev.created_by_id,
                                                                Event.title == ev.title)).first():
            continue
        if len(out) == MAX_NEW_DATES:   # the rest can be added later, so the series ends at the last date made
            until = to_local(out[-1].starts_at, off).date()
            break
        room = PracticeRoom(title=ev.title, level=ev.level, capacity=ev.capacity, host_id=ev.created_by_id,
                            duration_minutes=ev.duration_minutes, ends_at=starts + timedelta(minutes=ev.duration_minutes + 30))
        db.session.add(room)
        db.session.flush()
        new = Event(starts_at=starts, duration_minutes=ev.duration_minutes, created_by_id=ev.created_by_id, room_id=room.id,
                    **{k: getattr(ev, k) for k in COPIED_FIELDS})
        new.rsvps.append(EventRSVP(user_id=ev.created_by_id))
        db.session.add(new)
        out.append(new)
    if out:
        series = ev.series_id or secrets.token_hex(6)
        for e in same_series + out:
            e.series_id = series
            e.repeat_days = ",".join(map(str, sorted(set(had_days) | set(days))))
            e.repeat_until = max(until, had_until or until)
        db.session.flush()
    return out


def cancel(ev, by_id=None, tell=True):
    """Delete an event: tell the members who booked (and its batch), close its room, and keep a template from making it
    again. Its attached files go too: returns what to pass to practice.files.free after the commit."""
    from ..practice.files import drop_files
    keys = drop_files(ev.room) if ev.room else []
    for uid in recipient_ids(ev) if tell else ():
        if uid != by_id:
            notify(uid, "notif.event_cancelled", url_for("events.index"), title=ev.title, title_ar=ev.title)
    if ev.room:
        ev.room.is_open = False
    tpl = db.session.get(EventTemplate, ev.template_id) if ev.template_id else None
    if tpl:
        today = to_local(utcnow(), DEFAULT_OFFSET).date().isoformat()
        day = to_local(ev.slot_at or ev.starts_at, DEFAULT_OFFSET).date().isoformat()
        tpl.skip_dates = ",".join(sorted(d for d in tpl.skipped() | {day} if d >= today)) or None
    ReminderLog.query.filter_by(event_id=ev.id).delete()   # they point at the event and would block deleting it
    CirclePost.query.filter_by(event_id=ev.id).update({"event_id": None})   # its announcement says it was cancelled
    db.session.delete(ev)
    return keys


def template_values(tpl):
    return {k: getattr(tpl, k) for k in TEMPLATE_FIELDS + ("duration_minutes", "local_time", "weekdays")}


def apply_template(tpl, before, by_id=None, now=None):
    """Carry an edited template over to its upcoming events. `before` is template_values() from before the edit:
    whatever staff changed by hand on a single event is kept. Dates on a weekday the template no longer has stay
    as they are (members may have booked them). Returns how many events changed."""
    now = now or utcnow()
    hh, mm = (int(x) for x in tpl.local_time.split(":"))
    changed = 0
    for ev in Event.query.filter(Event.template_id == tpl.id, Event.starts_at > now).all():
        values = {k: getattr(tpl, k) for k in TEMPLATE_FIELDS
                  if getattr(tpl, k) != before[k] and (getattr(ev, k) or None) == (before[k] or None)}
        if "batch_id" in values:
            values["capacity"] = seats_for(values["batch_id"], values.get("capacity", ev.capacity))
        update_details(ev, values)
        ev.repeat_days = tpl.weekdays
        starts = ev.starts_at
        slot = ev.slot_at or ev.starts_at
        day = to_local(slot, DEFAULT_OFFSET).date()
        if tpl.local_time != before["local_time"] and day.weekday() in tpl.weekday_list():
            new_slot = to_utc(datetime(day.year, day.month, day.day, hh, mm), DEFAULT_OFFSET)
            if new_slot > now:
                starts = new_slot if ev.starts_at == slot else ev.starts_at
                ev.slot_at = new_slot
        duration = tpl.duration_minutes if ev.duration_minutes == before["duration_minutes"] else ev.duration_minutes
        moved = move(ev, starts, duration, by_id=by_id, now=now)
        changed += bool(values or moved)
    return changed
