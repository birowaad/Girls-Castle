"""Inviting the week's partner and friends to an event: who can be invited, the answer, the Telegram message."""
from datetime import timedelta

import pytest
from flask import g

from app.courses.partners import my_pair, partners_now
from app.extensions import db
from app.models import Event, EventInvite, EventRSVP, Friendship, Lesson, Notification, PracticeRoom, User
from app.models.base import utcnow
from app.telegram import bot
from app.telegram import event_invites as ei
from tests.conftest import login
from tests.test_partner_away import day
from tests.test_partners import SAT  # noqa: F401
from tests.test_task_nudges import texts, tg  # noqa: F401
from tests.test_voice import Fresh


def _event(host, going=(), **kw):
    room = PracticeRoom(title="Talk", host_id=host, capacity=8)
    db.session.add(room); db.session.flush()
    kw.setdefault("starts_at", utcnow() + timedelta(days=1))
    ev = Event(title="Coffee | talk", created_by_id=host, room_id=room.id, **kw)
    db.session.add(ev); db.session.flush()
    db.session.add_all([EventRSVP(event_id=ev.id, user_id=u) for u in {host, *going}])
    db.session.commit()
    return ev


@pytest.fixture
def friends(data):
    a, b = db.session.get(User, data["member"]), db.session.get(User, data["member2"])
    db.session.add(Friendship(requester_id=a.id, addressee_id=b.id, status="accepted"))
    db.session.commit()
    return a, b


def _in(app, user):
    c = Fresh(app.test_client())
    login(c, user.email)
    return c


def _keys(user):
    return [n.message_key for n in Notification.query.filter_by(user_id=user.id) if "event_invite" in n.message_key]


def test_invite_then_she_books(app, data, friends):
    a, b = friends
    ev = _event(data["admin"], going=[a.id])
    client, other = _in(app, a), _in(app, b)
    assert f'name="friend" value="{b.id}"' in client.get(f"/events/{ev.id}").get_data(as_text=True)
    for _ in range(2):                                                    # pressed twice
        client.post(f"/events/{ev.id}/invite", data={"friend": [b.id, data["trainer"], 9999]})
    i = EventInvite.query.one()
    assert (i.inviter_id, i.invitee_id, i.status) == (a.id, b.id, "pending") and _keys(b) == ["notif.event_invite"]
    page = other.get(f"/events/{ev.id}").get_data(as_text=True)
    assert "Sara invites you" in page and "/invite/decline" in page and 'data-confirm="rsvp-confirm"' not in page
    assert "Invited by Sara" in other.get("/events/?tab=mine").get_data(as_text=True)
    other.post(f"/events/{ev.id}/rsvp", data={"action": "join"})
    assert i.status == "accepted" and _keys(a) == ["notif.event_invite_yes"]
    assert "Coming ✓" in client.get(f"/events/{ev.id}").get_data(as_text=True)
    other.post(f"/events/{ev.id}/rsvp", data={"action": "cancel"})
    other.post(f"/events/{ev.id}/rsvp", data={"action": "join"})
    assert _keys(a) == ["notif.event_invite_yes"]                          # told once


def test_decline_is_quiet(app, data, friends):
    a, b = friends
    ev = _event(a.id)
    client, other = _in(app, a), _in(app, b)
    client.post(f"/events/{ev.id}/invite", data={"friend": b.id})
    other.post(f"/events/{ev.id}/invite/decline")
    assert EventInvite.query.one().status == "declined" and _keys(a) == []
    assert "Not this time" in client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert "evi-asked" not in other.get(f"/events/{ev.id}").get_data(as_text=True)


def test_who_cannot_invite_or_be_invited(app, data, friends):
    a, b = friends
    client = _in(app, a)

    def sent(ev):
        client.post(f"/events/{ev.id}/invite", data={"friend": b.id})
        return EventInvite.query.filter_by(event_id=ev.id).count()
    assert sent(_event(data["admin"])) == 0                                # she is not going herself
    assert sent(_event(a.id, starts_at=utcnow() - timedelta(days=1))) == 0
    assert sent(_event(a.id, capacity=1)) == 0                             # full
    paid = _event(data["admin"], access="paid", batch_id=data["batch"])
    from app.models import Enrollment
    db.session.add(Enrollment(user_id=a.id, batch_id=data["batch"], status="active")); db.session.commit()
    page = client.get(f"/events/{paid.id}").get_data(as_text=True)
    assert 'id="invite"' in page and f'name="friend" value="{b.id}"' not in page
    assert sent(paid) == 0                                                 # her friend is not in a paid course
    Friendship.query.delete(); db.session.commit()
    assert sent(_event(a.id)) == 0                                         # not friends any more


def test_partner_of_the_week_comes_first(app, client, data, tg):
    _p, b, ls, _pairs = day(app, client, data, 6)
    ls = Lesson.query.filter_by(slot="partner").order_by(Lesson.publish_at).first()
    ls.publish_at, ls.due_at = utcnow() - timedelta(hours=1), utcnow() + timedelta(days=1)
    db.session.commit()
    me = db.session.get(User, data["member"])
    mates = set(my_pair(me.id, ls, b).ids()) - {me.id}
    db.session.commit()
    assert mates and partners_now(me.id) == mates and partners_now(data["trainer"]) == set()
    ev = _event(me.id)
    g.pop("lang", None)
    page = _in(app, me).get(f"/events/{ev.id}").get_data(as_text=True)
    assert page.count('name="friend"') == len(mates) and "Your partner this week" in page


def _run(app, now):
    with app.test_request_context():
        return ei.run_event_invites(now)


def _press(app, data):
    return app.test_client().post("/telegram/webhook", json={"callback_query": {
        "id": "9", "data": data, "message": {"chat": {"id": 777, "type": "private"}}}},
        headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})


@pytest.fixture
def invited(app, data, friends):
    a, b = friends
    b.preferred_language, b.profile.telegram_chat_id, b.profile.tz_offset = "ar", "777", 120
    noon = (utcnow() + timedelta(days=1)).replace(hour=10, minute=0)
    ev = _event(a.id, starts_at=noon + timedelta(days=1))
    db.session.add(EventInvite(event_id=ev.id, inviter_id=a.id, invitee_id=b.id))
    db.session.commit()
    return a, b, ev, noon


def test_telegram_one_message_and_one_tap(app, tg, invited):
    a, b, ev, noon = invited
    assert _run(app, noon.replace(hour=1)) == 0                            # 3 in the morning
    assert _run(app, noon) == 1 and _run(app, noon) == 0
    [text] = texts(tg[0])
    assert "Sara تدعوكِ" in text and "Coffee" in text and "بتوقيت السودان" in text and "/streak_off" in text
    keys = tg[0][0][1]["reply_markup"]["inline_keyboard"]
    assert keys[0][0]["callback_data"] == f"evi:yes:{ev.id}" and keys[1][0]["url"].endswith(f"/events/{ev.id}")
    _press(app, f"evi:yes:{ev.id}")
    assert EventRSVP.query.filter_by(event_id=ev.id, user_id=b.id).count() == 1 and _keys(a) == ["notif.event_invite_yes"]
    _press(app, f"evi:yes:{ev.id}")
    _press(app, f"evi:no:{ev.id}")                                         # an old button never cancels a seat
    assert EventRSVP.query.filter_by(event_id=ev.id, user_id=b.id).count() == 1
    assert "تم حجز" in texts(tg[0])[1] and "محجوز" in texts(tg[0])[2]


def test_button_needs_an_invitation_and_the_right_to_book(app, tg, data, invited):
    _a, b, ev, _noon = invited
    other = _event(data["admin"])
    for bad in (f"evi:yes:{other.id}", "evi:yes:x", "evi:yes:999999", f"evi:hm:{ev.id}"):
        _press(app, bad)
    ev.access = "paid"; db.session.commit()
    _press(app, f"evi:yes:{ev.id}")
    assert EventRSVP.query.filter_by(user_id=b.id).count() == 0 and "غير متاح" in texts(tg[0])[-1]


def test_no_message_when_switched_off_and_retry_when_down(app, tg, invited, monkeypatch):
    _a, b, _ev, noon = invited
    monkeypatch.setattr(bot, "deliver", lambda *a, **k: bot.UNREACHED)
    assert _run(app, noon) == 0 and EventInvite.query.one().told_at is None
    b.profile.streak_reminders = False; db.session.commit()
    _run(app, noon)
    assert EventInvite.query.one().told == "skipped"


def test_deleting_the_event_removes_its_invitations(app, invited):
    a, _b, ev, _noon = invited
    _in(app, a).post(f"/events/{ev.id}/delete")
    assert EventInvite.query.count() == 0 and Event.query.count() == 0
