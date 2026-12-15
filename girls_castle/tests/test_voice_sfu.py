"""Voice through the media server (SFU): the server keeps the app secret, names tracks itself,
and lets a member pull only the voices of people in the same room."""
import pytest

from app.models import VoicePeer
from app.voice import sfu
from tests.test_voice import Fresh, login, _room


@pytest.fixture
def fake(app, monkeypatch):
    app.config.update(SFU_APP_ID="app", SFU_APP_SECRET="secret")
    calls = []
    n = {"s": 0}

    def call(method, path, body=None):
        calls.append((method, path, body))
        if path.endswith("/sessions/new"):
            n["s"] += 1
            return {"sessionId": f"S{n['s']}"}
        if path.endswith("/tracks/new"):
            if body.get("sessionDescription"):
                return {"sessionDescription": {"type": "answer", "sdp": "a"},
                        "tracks": [{"mid": t["mid"], "trackName": t["trackName"]} for t in body["tracks"]]}
            return {"sessionDescription": {"type": "offer", "sdp": "o"}, "requiresImmediateRenegotiation": True,
                    "tracks": [{"mid": str(i), "trackName": t["trackName"]} for i, t in enumerate(body["tracks"])]}
        return {}
    monkeypatch.setattr(sfu, "call", call)
    yield calls
    app.config.update(SFU_APP_ID=None, SFU_APP_SECRET=None)


def test_sfu_join_push_and_pull(app, data, fake):
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    assert ja["mode"] == "sfu" and ja["max"] == app.config["VOICE_MAX_PEERS_SFU"]
    assert "secret" not in str(ja) and "S1" not in str(ja)          # session ids and secret stay on the server
    jb = b.post(f"/practice/room/{room.id}/voice/join").get_json()
    # the browser cannot choose the track name
    r = a.post(f"/practice/room/{room.id}/voice/sfu/push", json={"sid": ja["sid"], "sdp": "v=0", "mid": "0"}).get_json()
    pushed = [c for c in fake if c[1].endswith("tracks/new")][-1][2]["tracks"][0]["trackName"]
    assert pushed == f"u{data['member']}-{ja['sid']}" and r["sessionDescription"]["type"] == "answer"
    # b sees that a now publishes, and pulls her voice into b's own receiving session
    peers = b.get(f"/practice/room/{room.id}/voice/poll?sid={jb['sid']}").get_json()["peers"]
    assert peers[0]["pub"] is True
    p = b.post(f"/practice/room/{room.id}/voice/sfu/pull", json={"sid": jb["sid"], "users": [data["member"]]}).get_json()
    assert p["map"][pushed]["id"] == data["member"] and p["requiresImmediateRenegotiation"]
    me_b = VoicePeer.query.filter_by(user_id=data["member2"]).first()
    assert fake[-1][1].endswith(f"/sessions/{me_b.sfu_sub}/tracks/new")
    assert b.post(f"/practice/room/{room.id}/voice/sfu/renegotiate", json={"sid": jb["sid"], "sdp": "x"}).status_code == 200
    assert b.post(f"/practice/room/{room.id}/voice/sfu/close", json={"sid": jb["sid"], "mids": ["0"]}).status_code == 200


def test_sfu_pull_ignores_people_outside_the_room_and_bad_sessions(app, data, fake):
    room, other = _room(data), _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{other.id}/voice/join").get_json()
    a.post(f"/practice/room/{other.id}/voice/sfu/push", json={"sid": ja["sid"], "sdp": "v=0", "mid": "0"})
    jb = b.post(f"/practice/room/{room.id}/voice/join").get_json()
    p = b.post(f"/practice/room/{room.id}/voice/sfu/pull", json={"sid": jb["sid"], "users": [data["member"]]}).get_json()
    assert not p.get("tracks") and not p.get("map")
    assert b.post(f"/practice/room/{room.id}/voice/sfu/pull", json={"sid": "nope", "users": []}).status_code == 409


def test_sfu_failure_is_reported_not_leaked(app, data, fake, monkeypatch):
    room = _room(data)
    a = Fresh(app.test_client()); login(a, "member@t.dev")

    def boom(*a, **k):
        raise sfu.SfuError("upstream said: secret details")
    monkeypatch.setattr(sfu, "call", boom)
    r = a.post(f"/practice/room/{room.id}/voice/join")
    assert r.status_code == 503 and r.get_json() == {"error": "media"}


def test_sfu_routes_hidden_when_not_configured(app, data):
    room = _room(data)
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    j = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    assert j["mode"] == "mesh"
    assert a.post(f"/practice/room/{room.id}/voice/sfu/push", json={"sid": j["sid"]}).status_code == 404
