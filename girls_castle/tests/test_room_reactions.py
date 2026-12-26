"""Practice rooms: quick reactions in the call, a pinned comment, and stopping a member's comments."""
from datetime import timedelta

from app.extensions import db
from app.models import ChatMessage, PracticeRoom, VoicePeer
from app.models.base import utcnow
from tests.test_room_tools import _call


def _say(c, room, body):
    return c.post(f"/practice/room/{room.id}/messages", json={"body": body})


def test_a_reaction_reaches_the_others_for_a_few_seconds(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert ph()["peers"][0]["react"] is None
    assert guest.post(base + "/react", json={"sid": sg, "e": "flower"}).status_code == 200
    code, at = ph()["peers"][0]["react"]
    assert code == "flower" and at > 0
    for bad in ("🌸", "<b>", None, ["clap"]):
        assert guest.post(base + "/react", json={"sid": sg, "e": bad}).status_code == 400
    assert guest.post(base + "/react", json={"sid": "old", "e": "clap"}).status_code == 409
    VoicePeer.query.filter_by(user_id=data["member2"]).one().react_at = utcnow() - timedelta(seconds=30)
    db.session.commit()
    assert ph()["peers"][0]["react"] is None


def test_the_host_pins_one_comment(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    one, two = _say(guest, room, "First").get_json()["id"], _say(host, room, "Read page 5").get_json()["id"]
    get = lambda c: c.get(f"/practice/room/{room.id}/messages?after={two}").get_json()  # noqa: E731
    assert get(guest)["pinned"] is None and pg()["chat"] == two
    assert guest.post(f"/practice/message/{one}/pin", json={"on": True}).status_code == 403
    assert host.post(f"/practice/message/{one}/pin", json={}).status_code == 400
    host.post(f"/practice/message/{one}/pin", json={"on": True})
    host.post(f"/practice/message/{two}/pin", json={"on": True})
    assert get(guest)["pinned"]["body"] == "Read page 5" and ChatMessage.query.filter_by(is_pinned=True).count() == 1
    host.post(f"/practice/message/{two}/hide")                           # removed: off the top and off open pages
    assert get(guest)["pinned"] is None and get(guest)["hidden"] == [two]
    host.post(f"/practice/message/{one}/pin", json={"on": True})
    host.post(f"/practice/message/{one}/pin", json={"on": False})
    assert get(guest)["pinned"] is None


def test_the_host_stops_a_members_comments(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    url = f"/practice/room/{room.id}/quiet"
    member2 = data["member2"]
    assert host.post(url, json={"user": member2, "on": True}).status_code == 404      # she has not written here
    _say(guest, room, "rude"); _say(host, room, "hello")
    assert guest.post(url, json={"user": data["member"], "on": True}).status_code == 403
    assert host.post(url, json={"user": data["member"], "on": True}).status_code == 403
    assert host.post(url, json={"user": "x", "on": True}).status_code == 400
    assert host.post(url, json={"user": member2, "on": True}).status_code == 200
    r = _say(guest, room, "again")
    assert r.status_code == 403 and r.get_json()["error"] == "quiet"
    assert guest.post(base + "/react", json={"sid": sg, "e": "clap"}).status_code == 403
    mine, hers = (c.get(f"/practice/room/{room.id}/messages").get_json() for c in (host, guest))
    assert mine["quiet"] == [member2] and not mine["me_quiet"] and hers["me_quiet"] and hers["quiet"] == []
    # the microphone is a separate decision, and "let everyone speak" does not bring the comments back
    assert pg()["mic_allowed"] is True
    host.post(base + "/mics", json={"allow": False}); host.post(base + "/mics", json={"allow": True})
    assert _say(guest, room, "again").status_code == 403
    sub = PracticeRoom(title="B", host_id=data["member"], parent_id=room.id); db.session.add(sub); db.session.commit()
    guest.get(f"/practice/room/{sub.id}")
    assert _say(guest, sub, "again").status_code == 403                  # breakouts follow
    host.post(url, json={"user": member2, "on": False})
    assert _say(guest, room, "thank you").status_code == 200


def test_the_room_page_shows_reactions_and_comments(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    for lang in ("ar", "en"):
        guest.get(f"/lang/{lang}"); host.get(f"/lang/{lang}")
        html = guest.get(f"/practice/room/{room.id}").get_data(as_text=True)
        assert html.count("data-react=") == 6 and "data-v-reacts" in html and "data-quick" in html and "data-unpin" not in html
        assert "data-unpin" in host.get(f"/practice/room/{room.id}").get_data(as_text=True)
        for missing in (">rchat.", '"rchat.', ">rreact.", '"rreact.'):
            assert missing not in html, missing
