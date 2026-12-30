"""Turn the active event templates into real events for the coming days.

Run from the admin page ("Create the next 7 days") or `flask events-generate`. It is safe to run again:
a template never gets two events for the same slot, even after staff move one of them to another time.
"""
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import Event, EventRSVP, EventTemplate, PracticeRoom
from ..models.base import utcnow
from .audience import seats_for
from .timing import DEFAULT_OFFSET, to_local, to_utc

# Short daily formats Abeer asked for; staff can load them as a starting point and edit or switch any off.
STARTERS = [
    ("Casual conversation", "speaking", "lifestyle", "20:00", 20,
     "A relaxed chat in English. Bring one thing you did today."),
    ("Shadowing", "listening", "speaking_practice", "19:00", 20,
     "Shadowing: we play a short clip together and speak along with it to work on rhythm and pronunciation."),
    ("Read together & pick out vocabulary", "book_club", "personal_development", "21:00", 25,
     "We read a short passage together and collect new words with examples."),
    ("Psychology talk", "speaking", "psychology", "20:30", 15,
     "A short conversation on an everyday psychology idea."),
    ("Self-development chat", "speaking", "personal_development", "18:30", 15,
     "Share one small habit you are building."),
    ("Career English", "speaking", "career", "17:30", 20,
     "Practise interview answers and talking about your work."),
]


def load_starters(host_id):
    n = 0
    for title, etype, cat, hhmm, dur, desc in STARTERS:
        if not EventTemplate.query.filter_by(title=title).first():
            db.session.add(EventTemplate(title=title, event_type=etype, category=cat, local_time=hhmm, duration_minutes=dur,
                                         description=desc, capacity=8, host_id=host_id, is_active=False))
            n += 1
    db.session.commit()
    return n


def _slot_taken(tpl, slot):
    return Event.query.filter(Event.template_id == tpl.id,
                              db.func.coalesce(Event.slot_at, Event.starts_at) == slot).first() is not None


def generate(days=7, offset=DEFAULT_OFFSET):
    """Create events for active templates over the next `days` days. Returns how many were created."""
    now = utcnow()
    today = to_local(now, offset).date()
    created = 0
    for tpl in EventTemplate.query.filter_by(is_active=True).all():
        try:
            hh, mm = (int(x) for x in tpl.local_time.split(":"))
        except ValueError:
            continue
        wanted = tpl.weekday_list()
        for i in range(days):
            d = today + timedelta(days=i)
            if d.weekday() not in wanted or d.isoformat() in tpl.skipped():
                continue
            starts = to_utc(datetime(d.year, d.month, d.day, hh, mm), offset)
            if starts <= now or _slot_taken(tpl, starts):
                continue
            capacity = seats_for(tpl.batch_id, tpl.capacity)
            room = PracticeRoom(title=tpl.title, level=tpl.level, capacity=capacity, host_id=tpl.host_id,
                                duration_minutes=tpl.duration_minutes,
                                ends_at=starts + timedelta(minutes=tpl.duration_minutes + 30))
            db.session.add(room)
            db.session.flush()
            ev = Event(kind="practice", title=tpl.title, description=tpl.description, category=tpl.category, level=tpl.level,
                       starts_at=starts, duration_minutes=tpl.duration_minutes, capacity=capacity,
                       created_by_id=tpl.host_id, room_id=room.id, event_type=tpl.event_type, template_id=tpl.id, slot_at=starts,
                       series_id=f"tpl{tpl.id}", repeat_days=tpl.weekdays, program_id=tpl.program_id,
                       batch_id=tpl.batch_id, access=tpl.access, split_size=tpl.split_size)
            db.session.add(ev)
            db.session.flush()
            db.session.add(EventRSVP(event_id=ev.id, user_id=tpl.host_id))
            try:
                db.session.commit()
                created += 1
            except IntegrityError:  # another worker made it a moment ago (unique template_id + slot_at)
                db.session.rollback()
    return created
