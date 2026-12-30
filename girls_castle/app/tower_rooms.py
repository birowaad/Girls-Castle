"""A tower challenge's session with many members: the platform splits them into small rooms of three (Abeer, 2026-12-28).

Everyone meets in the session's room. WAIT after the start (at once when there are more than CROWD), if SPLIT_FROM members
or more are there, they are divided at random into rooms of GROUP. Nobody is left in a room of one or two: one or two
extra members make one or two rooms of four. Fewer than SPLIT_FROM stay together.

After that a late member goes to the smallest room, and a member whose room mates left is moved to another room. No
background job: it happens on the room page's own polls (practice/routes.py). The small rooms are ordinary breakout
rooms, so the timer, the call and the minutes work as usual. Trainers and staff are never moved.

Other events are divided the same way when they have a room size (app/wheel/service.py split_size; Abeer, 2026-12-30:
"equal rooms, for a fair chance"): event_sizes() chooses the number of rooms that makes them equal whenever it can.
"""
import random
from datetime import timedelta

from .events.exclusive import on_team
from .extensions import db
from .models import Event, PracticeRoom, RoomMember, User
from .models.base import utcnow

GROUP = 3
SPLIT_FROM = 6
CROWD = 8
WAIT = timedelta(minutes=3)       # hello, microphones, and a moment for whoever is a little late
SPLIT_UNTIL = timedelta(minutes=12)    # later than this a running conversation is not interrupted


def group_sizes(n):
    """6: 3+3, 7: 4+3, 8: 4+4, 10: 4+3+3. Fewer than SPLIT_FROM: one room."""
    if n < SPLIT_FROM:
        return [n]
    rooms, extra = divmod(n, GROUP)
    return [GROUP + (i < extra) for i in range(rooms)]


def event_sizes(n, size):
    """Equal rooms of about `size` members: 8 in fours: 4+4, 10: 5+5, 9: 3+3+3, 7: 4+3. One more or one less than asked is
    fine when it makes the rooms equal; otherwise they differ by one member at most. Nobody is alone."""
    def key(rooms):
        low, high, off = n // rooms, -(-n // rooms), abs(n / rooms - size)
        fits = low >= size - 1 and high <= size + 1
        return (0, low != high, off, rooms) if fits else (1, off, low != high, rooms)
    rooms = min(range(1, max(n // 2, 1) + 1), key=key)
    low, extra = divmod(n, rooms)
    return [low + (i < extra) for i in range(rooms)]


def plan(root):
    """(event, sizes(n)) when this event's room divides its members into small rooms by itself, or None."""
    from .wheel.service import split_size
    ev = None if root.kind else Event.query.filter_by(room_id=root.id).first()
    if ev is None:
        return None
    if ev.tower_card_id:
        return ev, group_sizes
    size = split_size(ev)
    return (ev, lambda n: event_sizes(n, size)) if size else None


def _here(room, now, but=None):
    """The members in this room now, without the team."""
    ids = [m.user_id for m in room.present(now) if m.user_id != but]
    return [u.id for u in User.query.filter(User.id.in_(ids)) if not on_team(u)] if ids else []


def _split(root, members, now, sizes):
    random.shuffle(members)
    for k, size in enumerate(sizes, 1):
        small = PracticeRoom(title=f"{root.title[:140]} · غرفة {k}", level=root.level, capacity=root.capacity, host_id=root.host_id,
                             parent_id=root.id, ends_at=root.ends_at, duration_minutes=root.duration_minutes)
        db.session.add(small)
        db.session.flush()
        for uid in members[:size]:
            db.session.add(RoomMember(room_id=small.id, user_id=uid, last_seen=now))
        members = members[size:]


def _her_room(rooms, user_id):
    row = (RoomMember.query.filter(RoomMember.user_id == user_id, RoomMember.room_id.in_([r.id for r in rooms]))
           .order_by(RoomMember.id.desc()).first() if rooms else None)
    return next((r for r in rooms if row and r.id == row.room_id), None)


def next_room(room, user):
    """The small room she should go to now, or None to stay where she is. Commits when it changes something."""
    root, now = room.parent or room, utcnow()
    if root.kind or not room.is_open or not root.is_open or on_team(user):
        return None
    ev, sizes = plan(root) or (None, None)
    if ev is None or now < ev.starts_at:
        return None
    waiting = now < ev.starts_at + WAIT
    here = room.present(now)
    if room is root and not root.breakouts and (len(sizes(len(here))) < 2 or (waiting and len(here) <= CROWD)
                                                or now > ev.starts_at + SPLIT_UNTIL):
        return None
    if room is not root and any(m.user_id != user.id for m in here):
        return None
    # one request at a time decides for this session
    db.session.query(PracticeRoom).filter_by(id=root.id).populate_existing().with_for_update().one()
    db.session.expire(root, ["breakouts", "members"])
    members = _here(root, now)
    if room is root and not root.breakouts:
        if len(sizes(len(members))) < 2 or (waiting and len(members) <= CROWD) or user.id not in members:
            db.session.commit()
            return None
        _split(root, members, now, sizes(len(members)))
        db.session.expire(root, ["breakouts"])
    rooms = [b for b in root.breakouts if b.is_open and b.id != room.id]
    target = _her_room(rooms, user.id)
    if target is None:
        for b in rooms:
            db.session.expire(b, ["members"])
        counts = {b.id: len(_here(b, now, but=user.id)) for b in rooms}
        if room is not root:      # her room mates left: join others (of two members left alone, only one moves)
            db.session.expire(room, ["members"])
            if _here(room, now, but=user.id):
                rooms = []
            rooms = [b for b in rooms if counts[b.id] > 1 or (counts[b.id] == 1 and b.id < room.id)]
        target = min(rooms, key=lambda b: (counts[b.id] == 0, counts[b.id], b.id), default=None)
        if target is not None:
            db.session.add(RoomMember(room_id=target.id, user_id=user.id, last_seen=now))
    db.session.commit()
    return target


def settled(room, user):
    """She opened a small room: she is no longer counted in the other rooms of this session. The caller commits."""
    if room.parent_id is None or room.parent.kind or on_team(user):
        return
    others = [room.parent_id] + [b.id for b in room.parent.breakouts if b.id != room.id]
    RoomMember.query.filter(RoomMember.user_id == user.id, RoomMember.room_id.in_(others)).delete(synchronize_session=False)


# ---------------------------------------------------------------- "10 more minutes", once, when the members want it
EXTEND_MINUTES = 10               # added one time only to a session's room (Abeer, 2026-12-28)
EXTEND_FROM = timedelta(minutes=10)    # the question shows in the last minutes


def _session(room):
    """The challenge session this room (the main one or a small one) belongs to, or None."""
    return Event.query.filter(Event.room_id == (room.parent_id or room.id), Event.tower_card_id.isnot(None)).first()


def is_session(room):
    return _session(room) is not None


def _votes(room, now):
    """(ids of the members here who asked for more time, how many are needed: more than half of those here)."""
    here = _here(room, now)
    asked = {m.user_id for m in room.members if m.wants_more} & set(here)
    return asked, len(here) // 2 + 1


def extend_note(room, user):
    """The box of the room page, as for a partner call: {"text", "can", "extra"}; None when it is not time for it."""
    from .i18n import translate as t
    now = utcnow()
    ev = _session(room)
    if ev is None or not room.is_open or not room.ends_at or room.ends_at <= now:
        return None
    if room.extended:
        return {"text": t("tch.more_done", n=EXTEND_MINUTES), "can": False, "extra": 1}
    if room.ends_at - now > EXTEND_FROM or now < ev.starts_at:
        return None
    asked, need = _votes(room, now)
    if user.id in asked:
        text = t("tch.more_waiting", n=len(asked), need=need)
    else:
        text = t("tch.more_ask", n=EXTEND_MINUTES) + (" " + t("tch.more_votes", n=len(asked), need=need) if asked else "")
    return {"text": text, "can": user.id not in asked and not on_team(user), "extra": 0}


def ask_more(room, user):
    """She wants to stay longer. Once more than half of the members in this room asked, it gets its extra minutes, one
    time only; the other small rooms decide for themselves. The caller commits."""
    note = extend_note(room, user)
    if not note or not note["can"]:
        return
    db.session.query(PracticeRoom).filter_by(id=room.id).populate_existing().with_for_update().one()
    mine = RoomMember.query.filter_by(room_id=room.id, user_id=user.id).first()
    if mine is None or room.extended:
        return
    mine.wants_more, mine.last_seen = True, utcnow()
    db.session.flush()
    db.session.expire(room, ["members"])
    asked, need = _votes(room, utcnow())
    if len(asked) >= need:
        room.extended = True
        room.duration_minutes = (room.duration_minutes or 0) + EXTEND_MINUTES
        room.ends_at += timedelta(minutes=EXTEND_MINUTES)
        if room.parent is not None and room.parent.is_open:      # so she can still come back in from the challenge's page
            room.parent.ends_at = max(room.parent.ends_at, room.ends_at)
