"""The question wheel: a tool inside the events' and practice rooms that helps members talk.

Abeer, 2026-12-30: varied questions from easy to hard; the team fixes the topic and everyone keeps to it; the topic is
weekly, or changes twice a week, and is scheduled ahead; no page of its own, only inside the rooms; members of an event are divided into equal rooms so that
everyone gets a fair chance.

Nobody has to schedule anything (Abeer, 2026-12-30): slot_now() picks random topics for the coming weeks by itself, with
no topic coming back soon, so every member always finds the wheel. The team can change any of them.

The topic: the latest slot of the schedule that has started (Sudan date). It stays until the next one, so a week the team
forgot keeps the last topic instead of losing the wheel.

In a room everyone sees the same question. The turn goes to the member present who has had the fewest turns. "Step by
step" gives each member an easy question, then each a medium one, then each a hard one, and starts again.
"""
import random
from datetime import timedelta

from flask import g
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..events.exclusive import on_team, reserved
from ..events.timing import SUDAN_OFFSET, to_local
from ..models import Event, PracticeRoom, QuestionTopic, RoomSpin, SiteSetting, TopicSlot, User, WheelQuestion
from ..models.base import utcnow
from .bank import KINDS, LEVELS, TOPICS

COOLDOWN = timedelta(seconds=5)     # two members pressing together get one question
WHEEL_TYPES = ("speaking", "new_member", "club")
SPLIT_TYPES = ("speaking", "new_member")        # conversation events; a lesson or a club night stays together
DAYS_KEY, DAYS_DEFAULT = "wheel_days", (6, 2)      # the topic changes on Sunday and Wednesday (date.weekday())
PLAN_DAYS, REFILL_DAYS = 28, 14     # topics are chosen four weeks ahead, and again when less than two weeks are left
SPLIT_KEY, SPLIT_DEFAULT, SPLIT_SIZES = "event_split", 4, (2, 3, 4, 5, 6)


def today():
    return to_local(utcnow(), SUDAN_OFFSET).date()


# ---------------------------------------------------------------- topics and schedule
def load_bank():
    """Copy the ready topics that are not in the database yet. Commits when it adds something."""
    have = {s for s, in db.session.query(QuestionTopic.slug).filter(QuestionTopic.slug.isnot(None))}
    new = [x for x in TOPICS if x[0] not in have]
    for slug, ar, en, cells in new:
        topic = QuestionTopic(slug=slug, name_ar=ar, name_en=en)
        for kind, rows in cells.items():
            for level, (q_en, q_ar) in zip(LEVELS, rows):
                topic.questions.append(WheelQuestion(kind=kind, level=level, text_en=q_en, text_ar=q_ar))
        db.session.add(topic)
    if new:
        db.session.commit()


def ready(topic):
    """Can it be scheduled? It needs a question of every level."""
    return all(topic.count(level) for level in LEVELS)


def current_slot():
    return (TopicSlot.query.filter(TopicSlot.starts_on <= today()).order_by(TopicSlot.starts_on.desc()).first())


def coming_slots(limit=None):
    return TopicSlot.query.filter(TopicSlot.starts_on > today()).order_by(TopicSlot.starts_on).limit(limit).all()


def topic_now():
    """{"slot", "next"} for the line on the events and practice pages."""
    slot = slot_now()
    return {"slot": slot, "next": next(iter(coming_slots(1)), None)} if slot else None


def set_slot(day, topic):
    """The topic from this day on; a day has one topic. The caller commits."""
    slot = TopicSlot.query.filter_by(starts_on=day).first()
    if slot is None:
        slot = TopicSlot(starts_on=day)
        db.session.add(slot)
    slot.topic = topic
    return slot


def change_days():
    """The one or two weekdays on which the topic changes."""
    row = db.session.get(SiteSetting, DAYS_KEY)
    days = {int(x) for x in (row.value or "").split(",") if x in list("0123456")} if row else set()
    return tuple(sorted(days, key=lambda d: (d + 2) % 7)) or DAYS_DEFAULT        # the week starts on Saturday


def _pick(day, slots, topics):
    """A random topic for this day, not one of the last few and not the one after it."""
    before = [s.topic.id for s in slots if s.starts_on < day]
    after = [s.topic.id for s in slots if s.starts_on > day]
    near = before[-(len(topics) // 2):] + after[:1] if len(topics) > 1 else []
    return random.choice([x for x in topics if x.id not in near] or topics)


def plan_ahead():
    """Choose what is missing: a topic for today when there is none, and random topics for the coming weeks. Days that
    already have a topic are left alone. The caller commits."""
    now, slots = today(), TopicSlot.query.order_by(TopicSlot.starts_on).all()
    last = max([now] + [s.starts_on for s in slots])
    days = [] if any(s.starts_on <= now for s in slots) else [now]
    if last < now + timedelta(days=REFILL_DAYS):
        ahead = (now + timedelta(days=i) for i in range(1, PLAN_DAYS + 1))
        days += [d for d in ahead if d > last and d.weekday() in change_days()]
    topics = [x for x in QuestionTopic.query.order_by(QuestionTopic.id) if ready(x)] if days else []
    for day in days if topics else []:
        slots = sorted(slots + [set_slot(day, _pick(day, slots, topics))], key=lambda s: s.starts_on)


def slot_now():
    """The topic of today. Chooses the topics by itself when they are missing or about to run out, and then commits."""
    slot, day = current_slot(), today()
    last = db.session.query(db.func.max(TopicSlot.starts_on)).scalar()
    if slot is None or last < day + timedelta(days=REFILL_DAYS):
        try:
            load_bank()
            plan_ahead()
            db.session.commit()
        except IntegrityError:      # another member opened a page at the same moment and it was done for her
            db.session.rollback()
        slot = current_slot()
    return slot


def reshuffle(days):
    """New days for the topic to change, and new random topics after today. The caller commits."""
    db.session.merge(SiteSetting(key=DAYS_KEY, value=",".join(str(d) for d in sorted(days))))
    for s in coming_slots():
        db.session.delete(s)
    db.session.flush()
    plan_ahead()


# ---------------------------------------------------------------- equal rooms
def split_default():
    """Members per small room in conversation events; 0 = the team turned it off."""
    if "_event_split" not in g:
        row = db.session.get(SiteSetting, SPLIT_KEY)
        g._event_split = int(row.value) if row and (row.value or "").isdigit() else SPLIT_DEFAULT
    return g._event_split


def save_split_default(size):
    db.session.merge(SiteSetting(key=SPLIT_KEY, value=str(size if size in SPLIT_SIZES else 0)))
    g.pop("_event_split", None)


def split_from_form(form, current=None):
    """The event form's choice: None = automatic, 0 = everyone stays together, or members per room."""
    if "split_size" not in form:
        return current
    size = form.get("split_size", type=int)
    return size if size == 0 or size in SPLIT_SIZES else None


def split_size(ev):
    """Members per small room for this event, or 0 when it stays in one room."""
    if ev.tower_card_id:
        return 0            # its own rule: app/tower_rooms.py
    if ev.split_size is not None:
        return ev.split_size
    if ev.event_type not in SPLIT_TYPES or ev.book_id or ev.batch_id or ev.program_id or reserved(ev):
        return 0
    return split_default()


# ---------------------------------------------------------------- the wheel in a room
def shown_in(room):
    """The wheel is for conversation: practice rooms and conversation events, not courses, partner calls or book sessions."""
    root = room.parent or room
    if root.kind:
        return False
    ev = Event.query.filter_by(room_id=root.id).first()
    if ev is None:
        return True
    return ev.event_type in WHEEL_TYPES and not (ev.tower_card_id or ev.book_id or ev.batch_id or ev.program_id or reserved(ev))


def last_id(room):
    return db.session.query(db.func.max(RoomSpin.id)).filter(RoomSpin.room_id == room.id).scalar() or 0


def state(room):
    """The question everyone in the room sees now, or None."""
    spin = RoomSpin.query.filter_by(room_id=room.id).order_by(RoomSpin.id.desc()).first()
    if spin is None:
        return None
    q = spin.question
    return {"id": spin.id, "kind": q.kind, "level": q.level, "en": q.text_en, "ar": q.text_ar,
            "who": spin.user.full_name if spin.user else "", "uid": spin.user_id}


def _speakers(room):
    ids = [m.user_id for m in room.present()]
    users = User.query.filter(User.id.in_(ids)).all() if ids else []
    return [u for u in users if not on_team(u)] or users


def spin(room, level=None, swap=False):
    """Turn the wheel: choose the next member and her question. swap = another question for the same member.
    Returns the state, or None when there is no question. Commits."""
    slot = slot_now()       # before the lock, because it may commit
    db.session.query(PracticeRoom).filter_by(id=room.id).with_for_update().one()    # one spin at a time
    done = RoomSpin.query.filter_by(room_id=room.id).order_by(RoomSpin.id).all()
    last = done[-1] if done else None
    if slot is None or (last and last.created_at > utcnow() - COOLDOWN):
        db.session.commit()
        return state(room)
    members = _speakers(room)
    turns = {u.id: [s.id for s in done if s.user_id == u.id and not s.swapped] for u in members}
    if swap and last and last.user_id in turns:
        last.swapped = True
        who = last.user_id
        level = level or last.question.level
    else:
        who = min(turns, key=lambda uid: (len(turns[uid]), turns[uid][-1] if turns[uid] else 0, random.random()), default=None)
    if level not in LEVELS:
        level = LEVELS[len(turns.get(who, ())) % len(LEVELS)]
    pool = [q for q in slot.topic.questions if q.level == level] or list(slot.topic.questions)
    if not pool:
        db.session.commit()
        return state(room)
    here, heard = {}, {}
    for s in done:
        here[s.question_id] = here.get(s.question_id, 0) + 1
    if turns:       # questions these members already answered in other rooms come last
        for qid, n in (db.session.query(RoomSpin.question_id, db.func.count(RoomSpin.id))
                       .filter(RoomSpin.user_id.in_(turns)).group_by(RoomSpin.question_id)):
            heard[qid] = n
    q = min(pool, key=lambda x: (here.get(x.id, 0), heard.get(x.id, 0), random.random()))
    db.session.add(RoomSpin(room_id=room.id, question_id=q.id, user_id=who))
    db.session.commit()
    return state(room)
