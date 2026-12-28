"""Keeping the streak with a friend (تحدي الحماس مع صديقة): two friends, 7 / 14 / 21 days, a cheer and a small challenge a day.

- Only accepted friends (Friendship) can be invited, and nothing is shared before the friend accepts. From then on each
  sees on which of these days the other opened the castle, and nothing else (no tasks, marks or courses).
- Every day each may send the other one ready-made cheer (CHEERS) and one small challenge (DARES). No free text, so there
  is nothing to moderate. The friend presses "Done" and the sender is told.
- Nobody loses: the page counts the days they were both there. Either can leave at any time, without a message.
- At most MAX_OPEN invitations and challenges at once.

In the castle each step is a notification; on Telegram app/telegram/streak_nudges.py gathers them into one message.
Nothing here commits.
"""
from datetime import timedelta

from .courses.tasks import local_day
from .extensions import db
from .models import DUO_LENGTHS, Friendship, MemberDay, StreakDuo, StreakNote, User
from .models.base import utcnow
from .services import notify

MAX_OPEN = 3
SHOW_AFTER = 5            # days a finished challenge stays on the page with its result
AFTER_NO = timedelta(days=7)
CHEERS = {"proud": "👏", "strong": "💪", "heart": "🤍", "flame": "🔥", "crown": "👑"}
DARES = ("minute", "words", "room", "shadow", "coach", "photo", "song", "sentence")


def last_day(duo):
    return duo.starts_on + timedelta(days=duo.days - 1) if duo.starts_on else None


def running(duo, today=None):
    return duo.status == "active" and last_day(duo) >= (today or local_day(utcnow()))


def other(duo, user_id):
    return duo.friend if duo.inviter_id == user_id else duo.inviter


def _of(user_id):
    return StreakDuo.query.filter((StreakDuo.inviter_id == user_id) | (StreakDuo.friend_id == user_id))


def open_duos(user_id):
    """Her invitations waiting for an answer and her running challenges."""
    return [d for d in _of(user_id).filter(StreakDuo.status.in_(("pending", "active")))
            if other(d, user_id).is_active and (d.status == "pending" or running(d))]


def friends_to_invite(user):
    """Her friends without an open challenge with her. One who said no is not asked again for AFTER_NO, nor one whose
    invitation she took back for a day, so nobody gets the same invitation over and over."""
    busy = {other(d, user.id).id for d in open_duos(user.id)}
    for status, wait in (("declined", AFTER_NO), ("left", timedelta(days=1))):
        busy |= {d.friend_id for d in StreakDuo.query.filter(
            StreakDuo.inviter_id == user.id, StreakDuo.status == status, StreakDuo.starts_on.is_(None),
            StreakDuo.created_at > utcnow() - wait)}
    ids = set(Friendship.friend_ids(user.id)) - busy
    return [u for u in User.query.filter(User.id.in_(ids or [0])).order_by(User.full_name) if u.is_active and u.has_role("member")]


def _note(duo, author_id, kind, code=None):
    """Save it and tell the friend. False when she already sent one of this kind today."""
    day = local_day(utcnow())
    if StreakNote.query.filter_by(duo_id=duo.id, author_id=author_id, kind=kind, day=day).first():
        return False
    from flask import url_for
    to, author = other(duo, author_id), other(duo, other(duo, author_id).id)
    db.session.add(StreakNote(duo_id=duo.id, author_id=author_id, to_id=to.id, kind=kind, code=code, day=day))
    notify(to.id, "notif.duo_" + kind, url_for("member.streak", _anchor=f"duo-{duo.id}"),
           name=author.first_name.replace("|", " "), n=duo.days)
    return True


def invite(user, friend_id, days):
    """"ok", "limit" (too many open) or "no" (not a friend she can invite)."""
    if days not in DUO_LENGTHS or friend_id not in {u.id for u in friends_to_invite(user)}:
        return "no"
    if len(open_duos(user.id)) >= MAX_OPEN:
        return "limit"
    duo = StreakDuo(inviter_id=user.id, friend_id=friend_id, days=days, status="pending")
    db.session.add(duo)
    db.session.flush()
    _note(duo, user.id, "invite")
    return "ok"


def answer(duo, user, yes):
    if duo.status != "pending" or duo.friend_id != user.id:
        return False
    duo.status = "active" if yes else "declined"
    if yes:
        duo.starts_on = local_day(utcnow())
        _note(duo, user.id, "accept")
    return True


def leave(duo, user):
    """Also takes back an invitation that was not answered."""
    if duo.status in ("pending", "active"):
        duo.status = "left"


def send(duo, user, kind, code):
    if not running(duo) or code not in (CHEERS if kind == "cheer" else DARES if kind == "dare" else ()):
        return False
    return _note(duo, user.id, kind, code)


def dare_done(note, user):
    if note.kind != "dare" or note.to_id != user.id or note.done_at or not running(note.duo):
        return False
    note.done_at = utcnow()
    _note(note.duo, user.id, "done", note.code)
    return True


def cards(user, now=None):
    """What her page shows, invitations to her first: [{"duo", "friend", "state": "asked" | "sent" | "running" | "over",
    "together", "rows": [(user, [day state])], "today" (notes from her friend), "sent" (kinds she sent today), "day"}]."""
    today = local_day(now or utcnow())
    out = []
    for d in _of(user.id).filter(StreakDuo.status.in_(("pending", "active"))).order_by(StreakDuo.id.desc()):
        friend = other(d, user.id)
        if not friend.is_active:
            continue
        if d.status == "pending":
            out.append({"duo": d, "friend": friend, "state": "asked" if d.friend_id == user.id else "sent"})
            continue
        end = last_day(d)
        if end < today - timedelta(days=SHOW_AFTER):
            continue
        span = [d.starts_on + timedelta(days=i) for i in range(d.days)]
        seen = {(u, day) for u, day in db.session.query(MemberDay.user_id, MemberDay.day).filter(
            MemberDay.user_id.in_([user.id, friend.id]), MemberDay.kind == "visit",
            MemberDay.day >= d.starts_on, MemberDay.day <= end)}

        def row(u):
            return u, ["yes" if (u.id, day) in seen else "wait" if day >= today else "no" for day in span]
        notes = StreakNote.query.filter(StreakNote.duo_id == d.id, StreakNote.day >= today - timedelta(days=1)).order_by(StreakNote.id).all()
        out.append({"duo": d, "friend": friend, "state": "running" if end >= today else "over",
                    "day": min((today - d.starts_on).days + 1, d.days),
                    "together": sum(1 for day in span if (user.id, day) in seen and (friend.id, day) in seen),
                    "rows": [row(user), row(friend)],
                    "today": [n for n in notes if n.to_id == user.id and (n.kind == "dare" or n.kind == "cheer" and n.day == today)],
                    "sent": {n.kind: n for n in notes if n.author_id == user.id and n.day == today}})
    order = {"asked": 0, "running": 1, "sent": 2, "over": 3}
    return sorted(out, key=lambda c: order[c["state"]])
