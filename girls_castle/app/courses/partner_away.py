"""When a partner does not come to the daily partner call (the call itself: partners.py).

1. "Your partner is waiting for you": when a student opens her pair's room, the partners who are not there and have not
   finished get a site notification, and a Telegram message in their waking hours (same switches as the task reminders).
   At most PINGS_MAX per task for each of them, PING_GAP apart.
2. "My partner is absent": WAIT after that message with nobody coming, she can join another pair of the same day.
   She really moves (PartnerPair.user_ids), so its room opens for her and her minutes count by themselves; the minutes
   she already talked in the first room still count (partners.day_seconds).

The cases:
- one of a trio is absent: the two who came just go on together; nobody has to move.
- two of a trio are absent: the one who came moves, the other two are still a pair.
- her partner already finished her call, or moved away herself: no wait, she can join another pair at once.
- a student waiting alone elsewhere is chosen before a pair in the middle of its call.
- no pair is in its room (or all are full): she goes on the waiting list, her trainer is told, and she is notified as
  soon as someone of the batch opens a call room. She can press again at any time.

Every "absent" press is one PartnerMove row; the trainer reads them on the pairs page.
"""
import html
import threading
from datetime import timedelta

from flask import current_app, url_for

from ..extensions import db
from ..models.base import utcnow
from .partners import day_seconds, pair_minutes, pair_room, pairs_for

WAIT = timedelta(minutes=5)          # what the absent partner gets to answer; also the time a joining student has to arrive
PINGS_MAX = 2
PING_GAP = timedelta(hours=2)
GROUP_MAX = 4                        # a trio may take one more, never beyond

TEXT = {
    "ar": {"ping": "📞 <b>رفيقتكِ تنتظركِ</b>\nيا {name}، {partner} في غرفة مكالمة اليوم الآن.\nادخلي ليها، {n} دقايق وبتتم مهمتكم سوا 🤍",
           "open": "📞 <b>في مكالمة مفتوحة الآن</b>\nيا {name}، في زميلات في غرفة المكالمة. افتحي المهمة واضغطي «رفيقتي غائبة» وبتنضمي ليهن 🤍",
           "btn_ping": "ادخلي الغرفة", "btn_open": "افتحي المهمة"},
    "en": {"ping": "📞 <b>Your partner is waiting for you</b>\n{name}, {partner} is in today's call room now.\nJoin her: {n} minutes and you both finish the task 🤍",
           "open": "📞 <b>A call is open now</b>\n{name}, some classmates are in their call room. Open the task and press “My partner is absent” to join them 🤍",
           "btn_ping": "Enter the room", "btn_open": "Open the task"},
}


# ---------------------------------------------------------------- who is where
def in_room(room, now=None):
    """Ids of the members who have this room's page open now."""
    now = now or utcnow()
    if room is None or not room.is_open or (room.ends_at and room.ends_at <= now):
        return set()
    return {m.user_id for m in room.present(now)}


def _finished(ls, ids):
    from ..models import LessonProgress
    return {uid for (uid,) in db.session.query(LessonProgress.user_id).filter(
        LessonProgress.lesson_id == ls.id, LessonProgress.status == "completed", LessonProgress.user_id.in_(ids or [0]))}


def _key(ls, what):
    """TaskNudge key; with the opening day, so a lesson reused for a later batch starts again."""
    return f"{ls.id}:{ls.publish_at:%Y%m%d}:{what}" if ls.publish_at else f"{ls.id}:{what}"


def _pings(user_id, ls, what="p"):
    from ..models import TaskNudge
    from ..telegram.task_nudges import PARTNER
    return (TaskNudge.query.filter(TaskNudge.user_id == user_id, TaskNudge.kind == PARTNER,
                                   TaskNudge.key.in_([_key(ls, f"{what}{n}") for n in range(1, PINGS_MAX + 1)]))
            .order_by(TaskNudge.sent_at).all())


def waiting_row(user_id, ls):
    from ..models import PartnerMove
    return PartnerMove.query.filter_by(lesson_id=ls.id, user_id=user_id, to_pair_id=None).first()


def state(user_id, ls, pair, now=None):
    """Where her call stands: {"kind", "can" (may press "my partner is absent"), "wait" (minutes left), "absent" (ids)}.
    kind: done | together | trio (one of three is missing) | coming (someone is joining her) | enter (nobody was told
    yet: she has to open the room first) | waiting | absent | finished (her partner did her call already) | alone |
    searching (on the waiting list)."""
    from ..models import PartnerMove
    now = now or utcnow()
    out = {"kind": "done", "can": False, "wait": 0, "absent": []}
    if ls.is_closed(now) or user_id in _finished(ls, [user_id]):
        return out
    mates = [i for i in pair.ids() if i != user_id]
    here = in_room(pair.room, now)
    if any(i in here for i in mates):
        return dict(out, kind="together" if all(i in here for i in mates) else "trio")
    if mates and PartnerMove.query.filter(PartnerMove.lesson_id == ls.id, PartnerMove.to_pair_id == pair.id,
                                          PartnerMove.user_id.in_(mates), PartnerMove.moved_at > now - WAIT).first():
        return dict(out, kind="coming")
    expected = [i for i in mates if i not in _finished(ls, mates)]
    out["absent"] = expected
    if expected:
        told = [_pings(i, ls) for i in expected]
        if not all(told):
            return dict(out, kind="enter")
        left = max(p[-1].sent_at for p in told) + WAIT - now
        if left > timedelta(0):
            return dict(out, kind="waiting", wait=int(-(-left.total_seconds() // 60)))
    kind = "searching" if waiting_row(user_id, ls) else "absent" if expected else "finished" if mates else "alone"
    return dict(out, kind=kind, can=True)


def note(st):
    """The words for a state, shown in the room and on the task page ("" = nothing to say)."""
    from ..i18n import translate as t
    if st["kind"] in ("done", "together"):
        return ""
    return t("away.p_" + st["kind"], n=st["wait"])


# ---------------------------------------------------------------- "your partner is waiting for you"
def _telegram(app, row_id, chat_id, text, button):
    from ..models import TaskNudge
    from ..telegram import bot
    with app.app_context():
        if bot.send(chat_id, text, button):
            TaskNudge.query.filter_by(id=row_id).update({"telegram_ok": True})
            db.session.commit()


def _tell(user_id, ls, what, now, notif, path, **params):
    """One notification to one student, unless she already had her share. True when it went out. Commits."""
    from ..models import User
    from ..services import notify
    from ..telegram import absence, bot
    from ..telegram.task_nudges import PARTNER, WAKING, _claim, _wants, offset_of
    before = _pings(user_id, ls, what)
    if len(before) >= PINGS_MAX or (before and before[-1].sent_at > now - PING_GAP):
        return False
    user = db.session.get(User, user_id)
    if user is None or not user.is_active_account:
        return False
    local = now + timedelta(minutes=offset_of(user.profile) if user.profile else 180)
    row = _claim(user_id, local.date(), PARTNER, _key(ls, f"{what}{len(before) + 1}"), now)
    if row is None:
        return False
    notify(user_id, notif, path, **{k: v for k, v in params.items() if k != "n"})
    db.session.commit()
    if bot.enabled() and _wants(user.profile) and WAKING[0] <= local.hour < WAKING[1]:
        tx = TEXT[absence.lang_of(user)]
        kind = "ping" if what == "p" else "open"
        text = tx[kind].format(name=html.escape(user.first_name or user.full_name or ""),
                               partner=html.escape(str(params.get("name", ""))), n=params.get("n"))
        args = (current_app._get_current_object(), row.id, user.profile.telegram_chat_id, text,
                (tx["btn_" + kind], bot.site_url() + path))
        if current_app.config.get("TELEGRAM_SYNC"):
            _telegram(*args)
        else:       # she is opening the room: never make her wait for Telegram
            threading.Thread(target=_telegram, args=args, daemon=True).start()
    return True


def entered(room, user, now=None):
    """She opened a pair's room: tell the partners who are missing, and the students still looking for a pair."""
    from ..models import PartnerMove, PartnerPair
    from .week_plan import load
    now = now or utcnow()
    pair = PartnerPair.query.filter_by(room_id=room.id).first()
    if pair is None or user.id not in pair.ids() or pair.lesson.is_closed(now):
        return
    ls, here = pair.lesson, in_room(room, now)
    missing = [i for i in pair.ids() if i != user.id and i not in here]
    searching = [m.user_id for m in PartnerMove.query.filter_by(lesson_id=ls.id, batch_id=pair.batch_id, to_pair_id=None)
                 if m.user_id not in pair.ids()] if len(pair.ids()) < GROUP_MAX else []
    skip = _finished(ls, missing + searching)
    name, need = user.first_name or user.full_name, load(ls.module.program).get("partner_minutes") or 10
    if user.id not in _finished(ls, [user.id]):
        for uid in missing:
            if uid not in skip:
                _tell(uid, ls, "p", now, "notif.partner_waiting", url_for("courses.partner_room", lesson_id=ls.id), name=name, n=need)
    for uid in searching:
        own = next((p for p in pairs_for(ls, pair.batch, create=False) if uid in p.ids()), None)
        if uid not in skip and own and state(uid, ls, own, now)["can"]:      # nobody came to her meanwhile
            _tell(uid, ls, "w", now, "notif.partner_open", url_for("courses.lesson", lesson_id=ls.id))


def room_note(room, user):
    """For the room page of a partner call: {"text", "can"}; None for the team and other rooms."""
    from ..models import PartnerPair
    pair = PartnerPair.query.filter_by(room_id=room.id).first() if room.kind == "pair" else None
    if pair is None or user.id not in pair.ids():
        return None
    st = state(user.id, pair.lesson, pair)
    if st["kind"] == "enter":            # the trainer changed her pair while she was in the room
        entered(room, user)
        st = state(user.id, pair.lesson, pair)
    return {"text": note(st), "can": st["can"]}


# ---------------------------------------------------------------- "my partner is absent"
def _open_pair(user_id, ls, batch, now):
    """The best pair in its room now: a student waiting alone first, then whoever still has the most minutes to go."""
    from ..models import VoicePeer
    best = None
    for p in pairs_for(ls, batch, create=False):
        ids = p.ids()
        here = [i for i in ids if i in in_room(p.room, now)]
        if user_id in ids or not here or len(ids) >= GROUP_MAX:
            continue
        talking = VoicePeer.query.filter(VoicePeer.room_id == p.room_id, VoicePeer.user_id.in_(here),
                                         VoicePeer.last_seen >= now - timedelta(seconds=30)).count()
        rank = (_finished(ls, here) == set(here), len(here) > 1, not talking, len(ids),
                max(day_seconds(i, ls.id, batch.id) for i in here), p.id)
        if best is None or rank < best[0]:
            best = (rank, p)
    return best and best[1]


def join_other(user_id, ls, batch, now=None):
    """She says her partner is absent. Returns (result, pair): "moved" and her new pair, "none" (waiting list), or
    "no" when it is not possible now (state() says why). The caller commits."""
    from ..models import Lesson, PartnerMove, PartnerPair, RoomMember, User
    from ..services import notify
    now = now or utcnow()
    pairs_for(ls, batch)
    # one at a time for each day's call: two students left alone must not swap places
    db.session.query(Lesson.id).filter_by(id=ls.id).with_for_update().one()
    pairs = PartnerPair.query.filter_by(lesson_id=ls.id, batch_id=batch.id).populate_existing().all()
    mine = next((p for p in pairs if user_id in p.ids()), None)
    st = state(user_id, ls, mine, now) if mine else None
    if not st or not st["can"]:
        return "no", mine
    me = db.session.get(User, user_id)
    move = waiting_row(user_id, ls)
    new = move is None
    if new:
        move = PartnerMove(lesson_id=ls.id, batch_id=batch.id, user_id=user_id, from_pair_id=mine.id,
                           absent_ids=",".join(map(str, st["absent"])))
        db.session.add(move)
    target = _open_pair(user_id, ls, batch, now)
    if target is None:
        trainer = batch.instructor.user_id if batch.instructor else None
        if new and trainer:
            notify(trainer, "notif.partner_none", url_for("admin.partner_pairs", program_id=batch.program_id, lesson=ls.id),
                   name=me.full_name, title=ls.title_en, title_ar=ls.title_ar)
        return "none", mine
    left = [i for i in mine.ids() if i != user_id]
    mine.user_ids, target.user_ids = ",".join(map(str, left)), f"{target.user_ids},{user_id}"
    move.to_pair_id, move.moved_at = target.id, now
    if mine.room is not None:
        RoomMember.query.filter_by(room_id=mine.room_id, user_id=user_id).delete()
        mine.room.capacity, mine.room.is_open = max(len(left), 1), bool(left)
    room = pair_room(target, user_id)
    room.capacity = len(target.ids())
    if room.ends_at:                     # the call is running: one more partner, more time
        more = pair_minutes(target) - (room.duration_minutes or 0)
        if more > 0:
            room.duration_minutes += more
            room.ends_at += timedelta(minutes=more)
    name = me.first_name or me.full_name
    for i in target.ids():
        if i != user_id:
            notify(i, "notif.partner_joined", url_for("courses.partner_room", lesson_id=ls.id), name=name)
    if len(left) == 1 and left[0] in st["absent"]:       # her own partner is now alone: tell her what to do when she comes
        notify(left[0], "notif.partner_moved", url_for("courses.lesson", lesson_id=ls.id), name=name)
    db.session.flush()
    return "moved", target


def day_moves(ls, batch):
    """For the trainer's page: every "absent" press of the day, oldest first, with the names behind it."""
    from ..models import PartnerMove, User
    out = []
    for m in PartnerMove.query.filter_by(lesson_id=ls.id, batch_id=batch.id).order_by(PartnerMove.id):
        out.append({"user": m.user, "waiting": m.to_pair_id is None, "to": m.to_pair_id,
                    "absent": [u for u in (db.session.get(User, i) for i in m.absent()) if u]})
    return out
