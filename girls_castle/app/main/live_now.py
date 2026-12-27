"""'Now in the castle' strip on the homepage: open voice rooms, members present, and today's next sessions.

Privacy and honesty rules (Abeer, 2026-12-19):
- no member names, ever: only counts and session titles;
- small numbers are not shown (a count of 1 or 2 looks empty): below SHOW_MIN the strip names the next session instead;
- private course rooms (partner calls, a batch's live session) are not counted at all;
- guests see only public sessions; the full list stays inside Tower 01 (events and practice rooms).
"""
from datetime import timedelta

from ..events.exclusive import locked_for, paid_only
from ..models import Event, PracticeRoom
from ..models.base import utcnow

SHOW_MIN = 3          # show "N members in the rooms" only from this many
UPCOMING_HOURS = 24   # look this far ahead for the next sessions
MAX_SESSIONS = 3


def castle_now(user=None):
    now = utcnow()
    full = bool(user and user.is_authenticated and getattr(user, "has_full_access", False))
    rooms = PracticeRoom.query.filter(PracticeRoom.is_open.is_(True), PracticeRoom.parent_id.is_(None),
                                      PracticeRoom.kind.is_(None),
                                      (PracticeRoom.ends_at.is_(None)) | (PracticeRoom.ends_at > now)).all()
    live_rooms = [r for r in rooms if r.present(now)]
    people = len({m.user_id for r in live_rooms for m in r.present(now)})

    q = Event.query.filter(Event.is_published.is_(True),
                           Event.starts_at >= now - timedelta(hours=2),
                           Event.starts_at <= now + timedelta(hours=UPCOMING_HOURS))
    if not full:
        q = q.filter(Event.is_public.is_(True))
    sessions = []
    for e in q.order_by(Event.starts_at).limit(20):
        if e.ends_at <= now or (paid_only(e) if user is None else locked_for(e, user)):
            continue            # over, or a paid-course session she could not enter
        sessions.append({"event": e, "live": e.starts_at <= now,
                         "minutes": max(int((e.starts_at - now).total_seconds() // 60), 0)})
        if len(sessions) >= MAX_SESSIONS:
            break
    return {"rooms": len(live_rooms), "people": people, "show_counts": people >= SHOW_MIN,
            "sessions": sessions, "next": next((s for s in sessions if not s["live"]), None),
            "live_any": any(s["live"] for s in sessions) or people >= SHOW_MIN}
