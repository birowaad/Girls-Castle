"""Built-in voice room signalling: access control, handshake relay, capacity, rejoin."""
from datetime import timedelta

from app.extensions import db
from app.models import PracticeRoom, RoomMember, VoicePeer, VoiceSignal, User
from app.models.base import utcnow
from tests.conftest import login as _login
from flask import g


class Fresh:
    """Test client that forgets the cached user between requests (the test fixture shares one app context)."""
    def __init__(self, c):
        self.c = c

    def __getattr__(self, name):
        fn = getattr(self.c, name)

        def call(*a, **kw):
            g.pop("_login_user", None)
            return fn(*a, **kw)
        return call


def login(c, email):
    return _login(c, email)


def _room(data, **kw):
    room = PracticeRoom(title="Voice test", host_id=data["admin"], capacity=10, **kw)
    db.session.add(room); db.session.flush()
    for uid in (data["member"], data["member2"]):
        db.session.add(RoomMember(room_id=room.id, user_id=uid))
    db.session.commit()
    return room


def test_room_page_uses_builtin_voice(app, client, data):
    room = _room(data)
    login(client, "member@t.dev")
    html = client.get(f"/practice/room/{room.id}").get_data(as_text=True)
    assert "data-voicebox" in html and "voice.js" in html and "meet.jit.si" not in html


def test_handshake_is_relayed_only_between_peers(app, data):
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    assert ja["peers"] == [] and ja["ice"]
    jb = b.post(f"/practice/room/{room.id}/voice/join").get_json()
    assert [p["id"] for p in jb["peers"]] == [data["member"]]
    # A sees B, sends an offer, B receives it
    pa = a.get(f"/practice/room/{room.id}/voice/poll?sid={ja['sid']}").get_json()
    assert pa["peers"][0]["id"] == data["member2"]
    r = a.post(f"/practice/room/{room.id}/voice/signal", json={"sid": ja["sid"], "to": data["member2"], "to_sid": jb["sid"],
                                                               "kind": "offer", "payload": '{"type":"offer","sdp":"x"}'})
    assert r.status_code == 200
    pb = b.get(f"/practice/room/{room.id}/voice/poll?sid={jb['sid']}&muted=1").get_json()
    assert pb["signals"][0]["kind"] == "offer" and pb["signals"][0]["from"] == data["member"]
    assert db.session.get(VoicePeer, VoicePeer.query.filter_by(user_id=data["member2"]).first().id).muted
    # a wrong session id is rejected; bad kinds rejected
    assert a.get(f"/practice/room/{room.id}/voice/poll?sid=nope").status_code == 409
    assert a.post(f"/practice/room/{room.id}/voice/signal", json={"sid": ja["sid"], "to": data["member2"], "to_sid": jb["sid"],
                                                                  "kind": "evil", "payload": "x"}).status_code == 400
    # leave removes the peer
    b.post(f"/practice/room/{room.id}/voice/leave", json={"sid": jb["sid"]})
    assert a.get(f"/practice/room/{room.id}/voice/poll?sid={ja['sid']}").get_json()["peers"] == []


def test_outsiders_and_expired_guests_cannot_join(app, client, data):
    room = PracticeRoom(title="Private", host_id=data["admin"], capacity=10)
    db.session.add(room); db.session.commit()
    login(client, "member@t.dev")
    # not a member of the room
    assert client.post(f"/practice/room/{room.id}/voice/join").status_code == 403
    room2 = _room(data)
    u = db.session.get(User, data["member"]); u.trial_ends_at = utcnow() - timedelta(days=1); db.session.commit()
    assert client.post(f"/practice/room/{room2.id}/voice/join").status_code == 403


def test_capacity_and_rejoin(app, data):
    app.config["VOICE_MAX_PEERS"] = 1
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    first = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    r = b.post(f"/practice/room/{room.id}/voice/join")
    assert r.status_code == 409 and r.get_json()["error"] == "full"
    # rejoining (e.g. after a network drop) replaces the old session instead of counting twice
    again = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    assert again["sid"] != first["sid"] and VoicePeer.query.filter_by(room_id=room.id).count() == 1
    assert a.get(f"/practice/room/{room.id}/voice/poll?sid={first['sid']}").status_code == 409
    # someone who stopped polling for a while no longer takes a seat
    p = VoicePeer.query.first(); p.last_seen = utcnow() - timedelta(minutes=5); db.session.commit()
    assert b.post(f"/practice/room/{room.id}/voice/join").status_code == 200


def test_closed_room_ends_call(app, data):
    room = _room(data)
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    j = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    room.is_open = False; db.session.commit()
    assert a.get(f"/practice/room/{room.id}/voice/poll?sid={j['sid']}").status_code == 403
    VoiceSignal.query.delete(); db.session.commit()
