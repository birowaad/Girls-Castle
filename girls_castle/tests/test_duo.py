"""Keeping the streak with a friend: invitations, cheers, small challenges, and what each may see."""
from datetime import timedelta

import pytest

from app import duo
from app.courses.tasks import local_day
from app.extensions import db
from app.models import Friendship, MemberDay, Notification, StreakDuo, StreakNote, User
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh

URL = "/my-castle/streak/friends"


@pytest.fixture
def friends(data):
    a, b = db.session.get(User, data["member"]), db.session.get(User, data["member2"])
    db.session.add(Friendship(requester_id=a.id, addressee_id=b.id, status="accepted"))
    db.session.commit()
    return a, b


def _start(a, b, days=7, ago=0):
    d = StreakDuo(inviter_id=a.id, friend_id=b.id, days=days, status="active", starts_on=local_day(utcnow()) - timedelta(days=ago))
    db.session.add(d)
    db.session.commit()
    return d


def _keys(user):
    return [n.message_key for n in Notification.query.filter_by(user_id=user.id) if n.message_key.startswith("notif.duo_")]


def test_invite_accept_cheer_dare_done(app, friends):
    a, b = friends
    client, other = Fresh(app.test_client()), Fresh(app.test_client())
    login(client, a.email)
    assert 'value="invite"' in client.get("/my-castle/streak").get_data(as_text=True)
    client.post(URL, data={"action": "invite", "friend": b.id, "days": 21})
    client.post(URL, data={"action": "invite", "friend": b.id, "days": 21})        # pressed twice
    d = StreakDuo.query.one()
    assert (d.status, d.days, d.starts_on) == ("pending", 21, None) and _keys(b) == ["notif.duo_invite"]
    client.post(URL, data={"action": "accept", "duo": d.id})                        # she can't accept for her friend
    client.post(URL, data={"action": "cheer", "duo": d.id, "code": "proud"})        # nor write before the answer
    assert d.status == "pending" and StreakNote.query.count() == 1

    login(other, b.email)
    other.post(URL, data={"action": "accept", "duo": d.id})
    assert d.status == "active" and d.starts_on == local_day(utcnow()) and _keys(a) == ["notif.duo_accept"]
    for code in ("proud", "crown"):                                                 # one cheer a day
        client.post(URL, data={"action": "cheer", "duo": d.id, "code": code})
    client.post(URL, data={"action": "dare", "duo": d.id, "code": "anything she types"})
    client.post(URL, data={"action": "dare", "duo": d.id, "code": "words"})
    assert [(n.kind, n.code) for n in StreakNote.query.filter_by(author_id=a.id).order_by(StreakNote.id)] == [
        ("invite", None), ("cheer", "proud"), ("dare", "words")]
    dare = StreakNote.query.filter_by(kind="dare").one()
    client.post(URL, data={"action": "done", "duo": d.id, "note": dare.id})         # only the friend marks it done
    assert dare.done_at is None
    page = other.get("/my-castle/streak").get_data(as_text=True)
    assert f'id="duo-{d.id}"' in page and f'name="note" value="{dare.id}"' in page
    other.post(URL, data={"action": "done", "duo": d.id, "note": dare.id})
    assert dare.done_at and _keys(a) == ["notif.duo_accept", "notif.duo_done"]
    assert client.get("/my-castle/streak").status_code == 200


def test_only_friends_and_only_the_two(friends, client, data):
    a, b = friends
    login(client, a.email)
    client.post(URL, data={"action": "invite", "friend": data["admin"], "days": 7})
    client.post(URL, data={"action": "invite", "friend": b.id, "days": 400})
    assert StreakDuo.query.count() == 0
    third = User.query.filter(User.id.notin_([a.id, b.id])).first()
    d = _start(b, third)
    for action in ("accept", "cheer", "leave"):
        assert client.post(URL, data={"action": action, "duo": d.id, "code": "proud"}).status_code == 404
    assert d.status == "active"


def test_days_together_and_the_end(friends):
    a, b = friends
    d, today = _start(a, b, ago=3), local_day(utcnow())
    for u, ago in ((a, 3), (a, 2), (a, 1), (b, 3), (b, 1), (b, 9)):
        db.session.add(MemberDay(user_id=u.id, day=today - timedelta(days=ago), kind="visit"))
    db.session.commit()
    [c] = duo.cards(a)
    assert (c["state"], c["day"], c["together"]) == ("running", 4, 2)
    assert c["rows"][0][1] == ["yes"] * 3 + ["wait"] * 4 and c["rows"][1][1][:3] == ["yes", "no", "yes"]
    d.starts_on = today - timedelta(days=8)
    assert duo.cards(a)[0]["state"] == "over" and duo.open_duos(a.id) == [] and duo.friends_to_invite(a) == [b]
    assert not duo.send(d, a, "cheer", "proud")
    d.starts_on = today - timedelta(days=30)
    assert duo.cards(a) == []


def test_no_repeated_invitations_and_a_limit(app, friends, monkeypatch):
    a, b = friends
    with app.test_request_context():
        assert duo.invite(a, b.id, 7) == "ok"
        duo.answer(StreakDuo.query.one(), b, False)
    db.session.commit()
    assert duo.invite(a, b.id, 7) == "no" and duo.friends_to_invite(b) == [a]       # b may still invite a
    StreakDuo.query.one().created_at = utcnow() - timedelta(days=8)
    monkeypatch.setattr(duo, "MAX_OPEN", 0)
    assert duo.invite(a, b.id, 7) == "limit"


def test_removing_a_friend_ends_it(friends, client):
    a, b = friends
    d = _start(a, b)
    login(client, a.email)
    client.post(f"/my-castle/members/{b.id}/friend", data={"action": "remove"})
    assert Friendship.query.count() == 0 and d.status == "left"
