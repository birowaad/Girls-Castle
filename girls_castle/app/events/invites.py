"""Inviting companions to an event: her partner of the week (app/courses/partners.py) and her friends (Friendship).

- Who invites: whoever is coming herself (booked, hosts it, or it is for her batch), while it has not ended.
- Who can be invited: only someone who may book this event (exclusive.can_attend: paid-course sessions, own trainer,
  membership). The others are simply not in the list, and nothing says why: it is their own business.
- One invitation per companion per event, MAX_PER_EVENT and MAX_PER_DAY at most, no free text.
- An invitation does not hold a seat. She answers on the event page or with a button in Telegram.
- When she books, whoever invited her is told. "Not this time" is shown on the event page only, without a message.

Telegram: app/telegram/event_invites.py sends what waits (EventInvite.told_at). Nothing here commits.
"""
from datetime import timedelta

from ..extensions import db
from ..models import EventInvite, EventRSVP, Friendship, User
from ..models.base import utcnow
from ..services import notify
from .audience import invited
from .exclusive import can_attend

MAX_PER_EVENT = 10
MAX_PER_DAY = 20


def _plain(text):
    return (text or "").replace("|", " ")      # "|" separates a notification's values


def may_invite(ev, user):
    return bool(user.is_authenticated and ev.is_published and not ev.tower_card_id and ev.ends_at > utcnow()
                and (ev.created_by_id == user.id or invited(ev, user) or any(r.user_id == user.id for r in ev.rsvps))
                and can_attend(ev, user))


def _companions(user):
    """[(user, is she the partner of the week?)], partners first."""
    from ..courses.partners import partners_now
    partners = partners_now(user.id)
    ids = partners | set(Friendship.friend_ids(user.id))
    ids.discard(user.id)
    rows = User.query.filter(User.id.in_(ids or [0])).order_by(User.full_name).all()
    return sorted(((u, u.id in partners) for u in rows if u.is_active and u.has_role("member")), key=lambda x: not x[1])


def panel(ev, user):
    """What the "invite your companions" box shows, or None: {"choices": [(user, partner?)], "sent": [(user, state)],
    "left": how many more she may invite}. State: "going", "declined" or "pending"."""
    if not may_invite(ev, user):
        return None
    mine = EventInvite.query.filter_by(event_id=ev.id, inviter_id=user.id).order_by(EventInvite.id).all()
    going = {r.user_id for r in ev.rsvps}
    asked = {i.invitee_id for i in mine}
    full = ev.seats_left() <= 0
    return {
        "choices": [] if full else [(u, p) for u, p in _companions(user)
                                    if u.id not in going and u.id not in asked and can_attend(ev, u)],
        "sent": [(i.invitee, "going" if i.invitee_id in going else "declined" if i.status == "declined" else "pending")
                 for i in mine if i.invitee.is_active],
        "left": max(MAX_PER_EVENT - len(mine), 0), "full": full}


def invite(ev, user, ids):
    """Invite these companions. Returns how many invitations went out."""
    box = panel(ev, user)
    if not box:
        return 0
    from flask import url_for
    today = EventInvite.query.filter(EventInvite.inviter_id == user.id,
                                     EventInvite.created_at > utcnow() - timedelta(days=1)).count()
    chosen = [u for u, _partner in box["choices"] if u.id in ids][:max(min(box["left"], MAX_PER_DAY - today), 0)]
    for u in chosen:
        db.session.add(EventInvite(event_id=ev.id, inviter_id=user.id, invitee_id=u.id))
        notify(u.id, "notif.event_invite", url_for("events.detail", event_id=ev.id),
               name=_plain(user.first_name), title=_plain(ev.title))
    return len(chosen)


def waiting(user, event_ids=None):
    """{event id: [first names of who invited her]} for the invitations she has not answered."""
    q = EventInvite.query.filter_by(invitee_id=user.id, status="pending")
    if event_ids is not None:
        q = q.filter(EventInvite.event_id.in_(event_ids or [0]))
    out = {}
    for i in q.order_by(EventInvite.id):
        out.setdefault(i.event_id, []).append(i.inviter.first_name)
    return out


def _answer(ev, user, status):
    rows = EventInvite.query.filter_by(event_id=ev.id, invitee_id=user.id, status="pending").all()
    for i in rows:
        i.status = status
    return rows


def decline(ev, user):
    return bool(_answer(ev, user, "declined"))


def cancelled(ev, user):
    """She had booked and changed her mind: whoever invited her sees "not this time"."""
    EventInvite.query.filter_by(event_id=ev.id, invitee_id=user.id).update({"status": "declined"})


def book(ev, user):
    """Take a seat, after the caller checked that she may (can_attend). "ok", "already", "ended" or "full"."""
    from flask import url_for
    if any(r.user_id == user.id for r in ev.rsvps):
        return "already"
    if ev.ends_at < utcnow():
        return "ended"
    if ev.seats_left() <= 0:
        return "full"
    db.session.add(EventRSVP(event_id=ev.id, user_id=user.id))
    link, name, title = url_for("events.detail", event_id=ev.id), _plain(user.full_name), _plain(ev.title)
    inviters = {i.inviter_id for i in _answer(ev, user, "accepted")}
    for uid in inviters:
        notify(uid, "notif.event_invite_yes", link, name=_plain(user.first_name), title=title)
    if ev.created_by_id != user.id and ev.created_by_id not in inviters:
        notify(ev.created_by_id, "notif.rsvp", link, name=name, name_ar=name, title=title, title_ar=title)
    return "ok"
