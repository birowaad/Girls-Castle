"""Practice rooms: raised hand, camera lock, recording with consent, the small call window; and the installable app."""
import json
import os
from datetime import timedelta

from app.extensions import db
from app.models import PracticeRoom, VoicePeer
from app.models.base import utcnow
from tests.test_room_video import _two
from tests.test_voice import Fresh, login, _room
from tests.test_voice_sfu import fake  # noqa: F401

ONE, TWO = "a" * 16, "b" * 16


def _call(app, data):
    """member hosts the room; member2 is a guest in the same call."""
    room = _room(data)
    room.host_id = data["member"]; db.session.commit()
    host, guest = _two(app)
    base = f"/practice/room/{room.id}/voice"
    sh, sg = host.post(base + "/join").get_json()["sid"], guest.post(base + "/join").get_json()["sid"]
    return room, base, (lambda q="": host.get(f"{base}/poll?sid={sh}{q}").get_json()), \
        (lambda q="": guest.get(f"{base}/poll?sid={sg}{q}").get_json()), host, guest, sh, sg


def test_hands_keep_their_order_and_the_host_can_lower_them(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert pg()["hand"] == 0
    first = guest.post(base + "/hand", json={"sid": sg, "up": True}).get_json()["hand"]
    assert first and guest.post(base + "/hand", json={"sid": sg, "up": True}).get_json()["hand"] == first   # keeps her place
    assert ph()["peers"][0]["hand"] == first and pg()["hand"] == first
    host.post(base + "/hand", json={"sid": sh, "up": True})
    assert guest.post(base + "/hand", json={"sid": sg, "up": False, "user": data["member"]}).status_code == 403
    assert host.post(base + "/hand", json={"sid": sh, "up": True, "user": data["member2"]}).status_code == 403
    assert guest.post(base + "/hand", json={"sid": "old", "up": True}).status_code == 409
    # a short drop keeps her hand up; coming back after a long time does not
    sid = guest.post(base + "/join").get_json()["sid"]
    assert guest.get(f"{base}/poll?sid={sid}").get_json()["hand"] == first
    VoicePeer.query.filter_by(user_id=data["member2"]).first().last_seen = utcnow() - timedelta(minutes=5)
    db.session.commit()
    sid = guest.post(base + "/join").get_json()["sid"]
    assert guest.get(f"{base}/poll?sid={sid}").get_json()["hand"] == 0
    guest.post(base + "/hand", json={"sid": sid, "up": True})
    assert host.post(base + "/hand", json={"sid": sh, "up": False, "user": data["member2"]}).status_code == 200
    assert ph()["peers"][0]["hand"] == 0


def test_the_host_locks_the_cameras(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert pg("&cam=1")["cam"] is True
    assert guest.post(base + "/cams", json={"locked": True}).status_code == 403
    assert host.post(base + "/cams", json={"locked": True}).get_json()["locked"] is True
    got = pg("&cam=1")
    assert got["cam"] is False and got["cam_allowed"] is False and got["cams_locked"] is True
    assert ph("&cam=1")["cam"] is True                                  # she can still show herself
    sub = PracticeRoom(title="B", host_id=data["member"], parent_id=room.id); db.session.add(sub); db.session.commit()
    b = f"/practice/room/{sub.id}/voice"
    guest.get(f"/practice/room/{sub.id}")
    sid = guest.post(b + "/join").get_json()["sid"]
    assert guest.get(f"{b}/poll?sid={sid}&cam=1").get_json()["cam"] is False      # breakouts follow
    host.post(base + "/cams", json={"locked": False})
    assert pg("&cam=1")["cam"] is True


def test_camera_lock_also_blocks_the_media_server(app, data, fake):  # noqa: F811
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    pg("&cam=1")
    host.post(base + "/cams", json={"locked": True})
    assert guest.post(base + "/sfu/push", json={"sid": sg, "sdp": "v=0", "mid": "1", "kind": "cam"}).status_code == 409


def test_recording_is_for_managers_and_needs_each_members_yes(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert pg(f"&rec={ONE}")["rec"] is None and ph()["rec"] is None      # a guest cannot record
    assert ph("&rec=<script>")["rec"] is None
    r = ph(f"&rec={ONE}")["rec"]
    assert r["mine"] and r["yes"] == []
    seen = pg()["rec"]
    assert seen["id"] == ONE and not seen["mine"] and seen["who"] == "Sara Member" and "yes" not in seen
    pg(f"&rec_yes={TWO}")
    assert ph(f"&rec={ONE}")["rec"]["yes"] == []                         # a yes to another recording does not count
    pg(f"&rec_yes={ONE}")
    assert ph(f"&rec={ONE}")["rec"]["yes"] == [data["member2"]]
    pg()                                                                 # she changed her mind
    assert ph(f"&rec={ONE}")["rec"]["yes"] == []
    # one recording at a time
    t = Fresh(app.test_client()); login(t, "trainer@t.dev"); t.get(f"/practice/room/{room.id}")
    st = t.post(base + "/join").get_json()["sid"]
    got = t.get(f"{base}/poll?sid={st}&rec={TWO}").get_json()["rec"]
    assert got["id"] == ONE and not got["mine"]
    ph()
    assert t.get(f"{base}/poll?sid={st}&rec={TWO}").get_json()["rec"]["mine"] is True


def test_room_page_has_the_new_tools(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    for lang in ("ar", "en"):
        guest.get(f"/lang/{lang}")
        html = guest.get(f"/practice/room/{room.id}").get_data(as_text=True)
        for bit in ("data-v-hand", "data-v-camlock", "data-r-ask", "data-mini", "data-emoji", "room-keep.js", "room-record.js", "data-away", "data-v-pip", "room-away.js"):
            assert bit in html, bit
        assert 'data-manage="false"' in html
        for missing in ("voice.hand_", "voice.rec_", "mini.", "emoji.open", "away.", "guide."):
            assert f">{missing}" not in html and f'"{missing}' not in html, missing


def test_app_page_and_manifest(app, client):
    for lang in ("ar", "en"):
        client.get(f"/lang/{lang}")
        html = client.get("/app").get_data(as_text=True)
        assert html.count("data-install-for") == 3 and "app.ios1" not in html and "app.ios_calls" not in html
    m = json.loads(client.get("/static/manifest.json").get_data(as_text=True))
    assert m["id"] == "/" and m["display"] == "standalone"
    assert m["launch_handler"]["client_mode"][0] == "focus-existing"      # a link does not load over a running call
    for icon in m["icons"]:
        assert os.path.isfile(os.path.join(app.static_folder, icon["src"].replace("/static/", "")))
    for url in [m["start_url"]] + [s["url"] for s in m["shortcuts"]]:
        assert client.get(url).status_code in (200, 302), url


def test_microphone_help_in_the_room_and_on_the_event_page(app, data):
    """The microphone test, the steps for each browser and the room guide, in both languages with no missing text."""
    from app.models import Event
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    ev = Event(title="Chat", created_by_id=data["member"], starts_at=utcnow() + timedelta(minutes=5), room_id=room.id)
    db.session.add(ev); db.session.commit()
    for lang in ("ar", "en"):
        guest.get(f"/lang/{lang}")
        for url in (f"/practice/room/{room.id}", f"/events/{ev.id}"):
            html = guest.get(url).get_data(as_text=True)
            for bit in ("data-mic-try", "mic-check.js", "room.css", 'data-mic-for="android"', 'data-mic-for="iphone"', "rg-list"):
                assert bit in html, (url, bit)
            for missing in ("mic.", "guide.", "room."):
                assert f">{missing}" not in html and f'"{missing}' not in html.replace('"room.css', ""), (url, missing)
    ev.starts_at = utcnow() - timedelta(days=1); db.session.commit()
    assert "data-mic-try" not in guest.get(f"/events/{ev.id}").get_data(as_text=True)      # nothing to prepare for


def test_the_recording_buttons_are_in_the_main_row_for_the_host_only(app, data):
    room = _room(data)
    room.host_id = data["member"]; db.session.commit()
    host, guest = _two(app)
    page = host.get(f"/practice/room/{room.id}").get_data(as_text=True)
    row = page[page.index("data-v-bar"):page.index("data-r-note")]
    assert "data-r-toggle" in row and page.count("data-r-toggle") == 1
    assert "data-r-sheet" in page and "data-r-save" in page
    other = guest.get(f"/practice/room/{room.id}").get_data(as_text=True)
    assert "data-v-bar" in other and "data-r-toggle" not in other and "data-r-save" not in other


def test_what_is_shown_and_the_call_buttons_come_first(app, data):
    """A shared screen, a lesson and the cameras open above the call buttons, and all of it above the rest of the room."""
    room = _room(data)
    room.host_id = data["member"]; db.session.commit()
    for client in _two(app):                    # the host and a member get the same order
        page = client.get(f"/practice/room/{room.id}").get_data(as_text=True)
        order = ["data-stage ", "data-s-view", "data-p-stage", "data-v-tiles", "data-v-bar", "data-v-mute", "data-v-cam ", "data-s-toggle",
                 "data-v-camlock", "data-away ", "data-v-list", "data-chat ", "data-player ", "data-screen "]
        at = [page.index(x) for x in order]
        assert at == sorted(at), list(zip(order, at))
        assert page.count("data-s-view") == page.count("data-s-stop") == page.count("data-p-join") == 1
