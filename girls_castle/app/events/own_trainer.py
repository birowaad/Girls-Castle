"""Whose events a paid-course student may book (Abeer, 2026-12-29).

1. A student with a confirmed seat in a paid course that has not ended books only her own trainers' events. Events hosted
   by members are open to her as to everyone. Her trainers: the batch's instructor (or the course's lead instructor when
   the batch names none) and teachers with a seat in it (Enrollment.no_partner). A student of two courses has the trainers
   of both. An admin account that teaches no course is the administration, not another trainer: its events stay open.
   The host can still open one event to everyone ("All members", or open to guests).
2. Some hosts' events are only for named batches, whoever asks, paid or not: Ms. Mihad's are for Batch 1 of the Speaking
   Course level 2. The list is edited at Events > "Paid-course sessions" and kept in SiteSetting.

exclusive.py puts these together with the weekly paid-course times and is what every page asks.
"""
import re
from datetime import date

from flask import g

from ..extensions import db

SETTING_KEY = "host_only_batches"          # "user_id:batch_id,..."
MAX_ROWS = 10
_ROW = re.compile(r"(\d{1,9}):(\d{1,9})")
# Until the team saves its own list. Id and name must both match, so no other database is touched.
MIHAD_ID, MIHAD_NAME, LEVEL_2_ID = 22, "mihad", 2


def _default():
    from ..models import Batch, User
    host = db.session.get(User, MIHAD_ID)
    if host is None or not (host.full_name or "").strip().lower().startswith(MIHAD_NAME):
        return []
    batches = Batch.query.filter_by(program_id=LEVEL_2_ID).order_by(Batch.start_date, Batch.id).all()
    hers = {e.batch_id for e in host.enrollments if e.no_partner}
    pick = next((b for b in batches if b.id in hers), batches[0] if batches else None)
    return [(host.id, pick.id)] if pick else []


def host_batches():
    """[(host's user id, batch id)]: hosts whose events are only for these batches."""
    if "_host_batches" not in g:
        from ..models import SiteSetting
        row = db.session.get(SiteSetting, SETTING_KEY)
        g._host_batches = ([(int(m[1]), int(m[2])) for m in map(_ROW.fullmatch, row.value.split(",")) if m]
                           if row else _default())
    return g._host_batches


def save_host_batches(rows):
    """Save the list. An empty list is kept: no host is limited to a batch."""
    from ..models import Batch, SiteSetting, User
    good = [(u, b) for u, b in dict.fromkeys(rows)
            if u and b and db.session.get(User, u) and db.session.get(Batch, b)][:MAX_ROWS]
    value = ",".join(f"{u}:{b}" for u, b in good)
    row = db.session.get(SiteSetting, SETTING_KEY)
    if row is None:
        db.session.add(SiteSetting(key=SETTING_KEY, value=value))
    else:
        row.value = value
    g.pop("_host_batches", None)


def only_batch_ids(host_id):
    """The batches this host's events are limited to; empty = she is not limited."""
    return {b for u, b in host_batches() if u == host_id}


def only_batches(host_id):
    from ..models import Batch
    ids = only_batch_ids(host_id)
    return Batch.query.filter(Batch.id.in_(ids)).order_by(Batch.start_date).all() if ids else []


def _paid_seats(user):
    return [e for e in user.enrollments if e.paid and not e.batch.program.is_free]


def in_batches(user, batch_ids):
    return user.is_authenticated and any(e.batch_id in batch_ids for e in _paid_seats(user))


def trainer_of(batch):
    """The instructor of a batch, or of its course when the batch names none."""
    return batch.instructor or batch.program.lead_instructor


def teaches(host, batch):
    ins = trainer_of(batch)
    return bool(ins and ins.user_id == host.id) or any(e.batch_id == batch.id and e.no_partner for e in host.enrollments)


def is_trainer(host):
    """She teaches: a trainer's role, an instructor's account, or a teacher's seat in a batch."""
    from ..models import Instructor
    return (host.has_role("trainer") or any(e.no_partner for e in host.enrollments)
            or Instructor.query.filter_by(user_id=host.id).first() is not None)


def not_her_trainer(host, user):
    """`user` is in a paid course now, and this host is a trainer who teaches none of her courses."""
    from ..my_courses import LIVE_BATCH
    if not is_trainer(host):
        return False
    seats = _paid_seats(user)
    today = date.today()
    if not any(e.status == "active" and e.batch.status in LIVE_BATCH and e.batch.end_date >= today for e in seats):
        return False
    return not any(teaches(host, e.batch) for e in seats)


def unlinked_batches():
    """Running paid batches whose trainer has no account on the platform: her events can't be recognised as hers."""
    from ..models import Batch
    from ..my_courses import LIVE_BATCH
    rows = Batch.query.filter(Batch.status.in_(LIVE_BATCH), Batch.end_date >= date.today()).order_by(Batch.start_date)
    return [b for b in rows if not b.program.is_free and not (trainer_of(b) and trainer_of(b).user_id)]


def host_choices():
    """Teachers' accounts for the settings page."""
    from ..models import ADMIN, SUPER_ADMIN, TRAINER, Enrollment, Instructor, Role, User
    team = User.query.filter(User.role.has(Role.name.in_((SUPER_ADMIN, ADMIN, TRAINER))))
    users = {u.id: u for u in team}
    users.update({i.user.id: i.user for i in Instructor.query.filter(Instructor.user_id.isnot(None))})
    users.update({e.user.id: e.user for e in Enrollment.query.filter(Enrollment.no_partner.is_(True))})
    users.update({u.id: u for u in User.query.filter(User.id.in_({x for x, _ in host_batches()} or {0}))})
    return sorted(users.values(), key=lambda u: (u.full_name or "").lower())
