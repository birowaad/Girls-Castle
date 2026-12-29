"""Sessions only for students of the paid courses (Abeer, 2026-12-27: Saturday 7:30 pm and Tuesday 6:00 pm, Sudan time).

Two ways, both set by the team, nothing fixed in the code:
- a weekly list of times (Events > "Paid-course sessions", kept in SiteSetting): a session that starts at one of them
  is exclusive on its own, every week, however it was scheduled;
- a choice on each event or daily template (Event.access) that wins over the list: "paid" or "all".

Who enters an exclusive session: a member with a confirmed seat (payment checked by the team) in a paid course, running
or completed (founding.in_paid_course), a student of the event's own batch, its host, trainers and staff. Anyone else
sees the event with a kind note and an invitation to join a course. A guest whose trial ended but who has a confirmed
seat does enter: the course is what opens it, not the membership.

A teacher's session (the team, or a teacher whose account is an ordinary member's: is_teacher) is covered even when it
starts a little before or after the listed time (NEAR_MINUTES), and so is a practice room she opens on the spot, without
an event, that runs at that time (room_paid_only). Every check is on the room itself, so a shared link opens nothing.

On top of it, whose events a paid-course student may book, and the hosts who are for named batches only: own_trainer.py.
lock_reason joins all the rules.

The list does not touch Book Club and free-course sessions, nor a session opened by a member who is not in a paid course
herself (a chat between ordinary members that happens to be at that hour).
"""
import re

from flask import g, has_app_context

from ..extensions import db
from ..founding import in_paid_course
from .audience import invited
from .own_trainer import in_batches, not_her_trainer, only_batch_ids, only_batches
from .timing import SUDAN_OFFSET, to_local

ACCESS = ("paid", "all")             # Event.access / EventTemplate.access; None = follow the weekly list
SETTING_KEY = "paid_session_slots"   # "weekday@HH:MM@on,..." in Sudan time, Monday = 0
DEFAULT_SLOTS = ((5, "19:30", True), (1, "18:00", True))
MAX_SLOTS = 10
NEAR_MINUTES = 30                    # a teacher's event starting this close to a listed time still counts
ROOM_AFTER = 60                      # minutes after a listed time in which a room a teacher opens is that session
WEEK = 7 * 24 * 60
_SLOT = re.compile(r"([0-6])@((?:[01]\d|2[0-3]):[0-5]\d)@([01])")


def slots():
    """[(weekday, "HH:MM", on)] in Sudan time. The two sessions Abeer asked for until the team saves its own list."""
    if "_paid_slots" not in g:
        from ..models import SiteSetting
        row = db.session.get(SiteSetting, SETTING_KEY)
        g._paid_slots = ([(int(m[1]), m[2], m[3] == "1") for m in map(_SLOT.fullmatch, row.value.split(",")) if m]
                         if row else list(DEFAULT_SLOTS))
    return g._paid_slots


def save_slots(rows):
    """Save the list (invalid and repeated rows are dropped). An empty list is kept: no weekly time is exclusive."""
    from ..models import SiteSetting
    seen = {}
    for day, hhmm, on in rows:
        if _SLOT.fullmatch(f"{day}@{hhmm}@1"):
            seen[(int(day), hhmm)] = bool(on)
    value = ",".join(f"{d}@{h}@{int(on)}" for (d, h), on in list(seen.items())[:MAX_SLOTS])
    row = db.session.get(SiteSetting, SETTING_KEY)
    if row is None:
        db.session.add(SiteSetting(key=SETTING_KEY, value=value))
    else:
        row.value = value
    if has_app_context():
        g.pop("_paid_slots", None)


def on_team(user):
    return bool(user is not None and user.is_authenticated and (user.is_staff or user.has_role("trainer")))


def is_teacher(user):
    """The team, an instructor's account, or a teacher left out of the partner calls (Enrollment.no_partner)."""
    if on_team(user):
        return True
    if user is None or not user.is_authenticated:
        return False
    from ..models import Instructor
    return (any(e.no_partner for e in user.enrollments)
            or Instructor.query.filter_by(user_id=user.id).first() is not None)


def _minutes_after(dt):
    """Minutes from each active weekly time to this moment (UTC), counted round the week: 0 = exactly then,
    WEEK - 5 = five minutes before it."""
    at = to_local(dt, SUDAN_OFFSET)
    now = at.weekday() * 1440 + at.hour * 60 + at.minute
    return [(now - day * 1440 - int(hhmm[:2]) * 60 - int(hhmm[3:])) % WEEK for day, hhmm, on in slots() if on]


def paid_only(ev):
    """Is this event only for students of the paid courses?"""
    if ev.tower_card_id:      # a tower challenge's session has its own list of members (locked_for)
        return False
    if ev.access:
        return ev.access == "paid"
    if ev.book_id or (ev.program is not None and ev.program.is_free):
        return False
    after = _minutes_after(ev.starts_at)
    if 0 in after and in_paid_course(ev.creator):
        return True
    return any(m < NEAR_MINUTES or m > WEEK - NEAR_MINUTES for m in after) and is_teacher(ev.creator)


def batch_only(ev):
    """Its host's events are only for named batches (own_trainer.host_batches), whatever the event's own choice says."""
    return not ev.tower_card_id and bool(only_batch_ids(ev.created_by_id))


def reserved(ev):
    """Closed to ordinary members and visitors: a paid-course session, or a host who is for named batches only."""
    return batch_only(ev) or paid_only(ev)


def _host_lock(host, user, paid):
    """Why this host's session is closed to `user` ("batch", "paid", "trainer"), or None. `paid`: a paid-course session."""
    if user.is_authenticated and (host.id == user.id or is_teacher(user)):
        return None
    batches = only_batch_ids(host.id)
    if batches:
        return None if in_batches(user, batches) else "batch"
    if paid and not (user.is_authenticated and in_paid_course(user)):
        return "paid"
    return "trainer" if user.is_authenticated and not_her_trainer(host, user) else None


def lock_reason(ev, user):
    """Why she may not book or enter this event, or None when none of these rules stops her:
    "tower"   a tower challenge's session, and the team did not add her to its level;
    "batch"   its host's events are only for named batches, and she is in none of them;
    "paid"    a paid-course session, and she is not a paid-course student (a visitor never is);
    "trainer" she is in a paid course and the host is a trainer, but not hers (own_trainer.py)."""
    if ev.tower_card_id:
        return None if on_team(user) or invited(ev, user) else "tower"
    paid = paid_only(ev)
    why = _host_lock(ev.creator, user, paid)
    if why in ("paid", "trainer") and invited(ev, user):
        return None                    # the team linked this event to her batch
    if why == "trainer" and (ev.access == "all" or (ev.is_public and not paid)):
        return None                    # opened to everyone on purpose
    return why


def locked_for(ev, user):
    return lock_reason(ev, user) is not None


def room_event(room):
    from ..models import Event
    return Event.query.filter_by(room_id=room.parent_id or room.id).first()


def room_paid_only(room, ev=None):
    """Is this room (or the main room of this breakout) only for students of the paid courses? A room without an event
    is, when a teacher opened it and it runs at a listed time: opened before it and still open then, or up to an hour
    after. A challenge's live room is not: it is for the members of the challenge."""
    root = room.parent or room
    if root.kind:                      # a partner call or a batch's live session has its own, narrower rule
        return False
    ev = ev or room_event(root)
    if ev:
        return paid_only(ev)
    opened = root.created_at
    lasts = (root.ends_at - opened).total_seconds() / 60 if root.ends_at else ROOM_AFTER
    if not any(m < ROOM_AFTER or WEEK - m < lasts for m in _minutes_after(opened)) or not is_teacher(root.host):
        return False
    from ..models import Challenge
    return Challenge.query.filter_by(room_id=root.id).first() is None


def room_lock_reason(room, user, ev=None):
    root = room.parent or room
    ev = ev or room_event(root)
    if ev:
        return lock_reason(ev, user)
    return _host_lock(root.host, user, True) if room_paid_only(root) else None


def room_locked_for(room, user, ev=None):
    return room_lock_reason(room, user, ev) is not None


def can_attend(ev, user):
    """The whole rule for booking and entering an event."""
    if not user.is_authenticated or locked_for(ev, user):
        return False
    if ev.tower_card_id or reserved(ev):      # the seat in the course opens it, not the membership
        return True
    return ev.is_public or user.has_full_access or invited(ev, user)


def batch_names(host_id):
    from ..i18n import get_locale
    lang = get_locale()
    return (" / " if lang == "en" else " أو ").join(f"{b.program.t('name', lang)} · {b.name}" for b in only_batches(host_id))


def badge(ev):
    """The short label of an event that is not for everyone, or None."""
    from ..i18n import translate as t
    if batch_only(ev):
        return t("paidev.badge_batch", batch=batch_names(ev.created_by_id))
    return t("paidev.badge") if paid_only(ev) else None


def note_for(why, host):
    """What the note (partials/paid_note.html) needs to explain the lock."""
    return {"why": why, "host": host.full_name, "batch": batch_names(host.id) if why == "batch" else ""}


def seat_waiting(user):
    """She asked for a seat in a paid course and the team has not confirmed the payment yet."""
    return user.is_authenticated and any(e.status == "pending" and not e.batch.program.is_free for e in user.enrollments)


def access_from_form(form, user, current=None):
    """The teacher's choice for this event; anyone else leaves it as it is."""
    if not is_teacher(user) or "access" not in form:
        return current
    return form.get("access") if form.get("access") in ACCESS else None
