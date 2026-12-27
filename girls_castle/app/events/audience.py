"""Who an event is for, beyond the members who booked it.

An event is normally announced only to the members who booked ("I will attend"). Staff and the batch's trainer can
also link it to a batch (Event.batch_id): then every student with a confirmed seat in that batch gets its reminders,
and can enter its room, without booking. Weekly events copy the link to every date.
"""
from flask_login import current_user

from ..extensions import db
from ..models import Batch, Enrollment, Instructor, PAID_ENROLLMENT

LINKABLE = ("upcoming", "open", "running")


def batch_student_ids(batch_id):
    if not batch_id:
        return set()
    return {uid for (uid,) in db.session.query(Enrollment.user_id)
            .filter(Enrollment.batch_id == batch_id, Enrollment.status.in_(PAID_ENROLLMENT))}


def recipient_ids(ev):
    """Everyone to notify about this event: the members who booked and the students of its batch. A tower challenge's
    session is for the members with a seat in its level."""
    if ev.tower_card_id:
        from ..tower_challenge import event_member_ids
        return event_member_ids(ev)
    return {r.user_id for r in ev.rsvps} | batch_student_ids(ev.batch_id)


def my_batch_ids(user):
    return [bid for (bid,) in db.session.query(Enrollment.batch_id)
            .filter(Enrollment.user_id == user.id, Enrollment.status.in_(PAID_ENROLLMENT))]


def invited(ev, user):
    """She is a student of the batch this event is for, or has a seat in the tower challenge it belongs to."""
    if ev.tower_card_id:
        from ..tower_challenge import event_seat
        return event_seat(ev, user)
    return bool(ev.batch_id and user.is_authenticated and user.id in batch_student_ids(ev.batch_id))


def batch_choices(current=None):
    """Batches this user may link an event to: any running batch for admins, her own for a trainer, none for members.
    `current` (the batch already linked) stays in the list so saving the form does not drop it."""
    if not current_user.is_authenticated:
        return []
    q = Batch.query.filter(Batch.status.in_(LINKABLE)).order_by(Batch.start_date.desc())
    if current_user.is_staff:
        rows = q.all()
    elif current_user.has_role("trainer"):
        rows = q.join(Instructor).filter(Instructor.user_id == current_user.id).all()
    else:
        return []
    if current and current not in rows:
        rows.append(current)
    return rows


def batch_from_form(form, current=None):
    """The batch id picked in the form, or the current one when this user has no say in it."""
    keep = current.id if current else None
    if "batch_id" not in form:
        return keep
    raw = form.get("batch_id", type=int)
    allowed = {b.id for b in batch_choices(current)}
    if not allowed or (raw and raw not in allowed):
        return keep
    return raw or None


def seats_for(batch_id, capacity):
    """Enough seats for the whole batch and the host, so nobody who was reminded finds the room full."""
    return max(capacity, min(len(batch_student_ids(batch_id)) + 1, 50)) if batch_id else capacity
