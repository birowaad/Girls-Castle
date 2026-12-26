"""Practice rooms: the host opens and closes the members' microphones, the same in every kind of room."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import PracticeRoom, RoomMember, RoomLimit, VoicePeer, VoiceSession
from app.models.base import utcnow
from tests.test_room_tools import _call
from tests.test_voice import Fresh, login, _room
from tests.test_voice_sfu import fake  # noqa: F401


def test_the_host_closes_and_opens_one_microphone(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert pg()["mic_allowed"] is True and ph()["peers"][0]["off"] is False
    assert pg()["peers"][0]["host"] is True and ph()["peers"][0]["host"] is False
    assert host.post(base + "/mics", json={"user": data["member2"], "allow": False}).status_code == 200
    got = pg("&muted=0")                                                 # her browser says open: the server knows better
    assert got["mic_allowed"] is False
    seen = ph()["peers"][0]
    assert seen["off"] is True and seen["muted"] is True
    # leaving the call or the room and coming back does not open it
    guest.post(base + "/leave", json={"sid": sg})
    guest.post(f"/practice/room/{room.id}/leave")
    guest.get(f"/practice/room/{room.id}")
    back = guest.post(base + "/join").get_json()
    assert back["mic_allowed"] is False
    # she asks by raising her hand; being allowed takes it down
    guest.post(base + "/hand", json={"sid": back["sid"], "up": True})
    host.post(base + "/mics", json={"user": data["member2"], "allow": True})
    got = guest.get(f"{base}/poll?sid={back['sid']}").get_json()
    assert got["mic_allowed"] is True and got["hand"] == 0


def test_mute_everyone_then_give_the_word(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert host.post(base + "/mics", json={"allow": False}).get_json()["locked"] is True
    assert pg()["mic_allowed"] is False and ph()["mic_allowed"] is True and ph()["mics_locked"] is True
    host.post(base + "/mics", json={"user": data["member2"], "allow": True})
    assert pg()["mic_allowed"] is True
    host.post(base + "/mics", json={"allow": False})                     # quiet again, also for who was allowed
    assert pg()["mic_allowed"] is False
    host.post(base + "/mics", json={"allow": True})
    assert pg()["mic_allowed"] is True and not RoomLimit.query.filter(RoomLimit.mic.isnot(None)).count()


def test_only_the_host_trainers_and_staff_run_the_microphones(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert guest.post(base + "/mics", json={"allow": False}).status_code == 403
    assert guest.post(base + "/mics", json={"user": data["member2"], "allow": True}).status_code == 403
    t = Fresh(app.test_client()); login(t, "trainer@t.dev"); t.get(f"/practice/room/{room.id}")
    t.post(base + "/join")
    assert t.post(base + "/mics", json={"user": data["member2"], "allow": False}).status_code == 200
    assert host.post(base + "/mics", json={"user": data["trainer"], "allow": False}).status_code == 403
    for bad in ({}, {"allow": "no"}, {"user": "x", "allow": True}, {"user": None, "allow": False}, {"user": True, "allow": False}):
        assert host.post(base + "/mics", json=bad).status_code == 400, bad
    assert host.post(base + "/mics", json={"user": 99999, "allow": False}).status_code == 404


def test_the_room_is_not_left_silent_without_its_host(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    host.post(base + "/mics", json={"allow": False})
    me = VoicePeer.query.filter_by(user_id=data["member"]).one()
    me.last_seen = utcnow() - timedelta(seconds=60); db.session.commit()
    assert pg()["mic_allowed"] is False                                  # a short drop of the host changes nothing
    me = VoicePeer.query.filter_by(user_id=data["member"]).one()
    me.last_seen = utcnow() - timedelta(seconds=130); db.session.commit()
    assert pg()["mic_allowed"] is True
    host.post(base + "/join")
    assert pg()["mic_allowed"] is False
    host.post(base + "/leave", json={"sid": VoicePeer.query.filter_by(user_id=data["member"]).one().sid})
    assert pg()["mic_allowed"] is True


def test_listening_while_muted_by_the_host_still_counts(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)

    def beat():
        """One heartbeat 10 s after the last, in a call muted for 40 minutes."""
        s = VoiceSession.query.filter_by(user_id=data["member2"], sid=sg).one()
        s.last_beat, s.muted_since = utcnow() - timedelta(seconds=10), utcnow() - timedelta(minutes=40)
        before = s.seconds; db.session.commit()
        pg("&muted=1")
        return VoiceSession.query.filter_by(user_id=data["member2"], sid=sg).one().seconds - before
    assert beat() == 0                                                   # muted by herself for long: an idle tab
    host.post(base + "/mics", json={"allow": False})
    assert beat() >= 9


def test_breakout_rooms_have_their_own_microphones(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    host.post(base + "/mics", json={"allow": False})
    sub = PracticeRoom(title="B", host_id=data["member"], parent_id=room.id); db.session.add(sub); db.session.commit()
    b = f"/practice/room/{sub.id}/voice"
    for c in (guest, host):
        c.get(f"/practice/room/{sub.id}")
        assert c.post(b + "/join").get_json()["mic_allowed"] is True
    assert host.post(b + "/mics", json={"allow": False}).status_code == 200
    assert guest.post(b + "/join").get_json()["mic_allowed"] is False


def test_the_same_with_the_media_server(app, data, fake):  # noqa: F811
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    host.post(base + "/mics", json={"user": data["member2"], "allow": False})
    assert pg()["mic_allowed"] is False and ph()["peers"][0]["off"] is True


@pytest.mark.parametrize("kind", [None, "pair", "live", "breakout"])
def test_every_kind_of_room_is_the_same_page(app, data, kind):
    """One page for all rooms: consent before recording, the round buttons, a microphone on every circle. A student who
    opened a course room first does not run it."""
    from app.models import CourseModule, Enrollment, Lesson, PartnerPair, Batch
    room = _room(data)
    room.host_id = data["member"]
    if kind == "breakout":
        room = PracticeRoom(title="B", host_id=data["member"], parent_id=room.id); db.session.add(room)
    elif kind:
        room.kind, room.batch_id = kind, data["batch"]
        for uid in (data["member"], data["member2"]):
            if not Enrollment.query.filter_by(user_id=uid, batch_id=data["batch"]).first():
                db.session.add(Enrollment(user_id=uid, batch_id=data["batch"], status="active"))
        if kind == "pair":
            m = CourseModule(program=db.session.get(Batch, data["batch"]).program, title_en="M", title_ar="م")
            ls = Lesson(module=m, title_en="Call", title_ar="مكالمة"); db.session.add_all([m, ls]); db.session.flush()
            db.session.add(PartnerPair(lesson_id=ls.id, batch_id=data["batch"], room_id=room.id,
                                       user_ids=f"{data['member']},{data['member2']}"))
    db.session.commit()
    runs = kind in (None, "breakout")
    for email, mics, manage in (("member@t.dev", runs, kind != "live"), ("trainer@t.dev", True, True)):
        c = Fresh(app.test_client()); login(c, email)
        for lang in ("ar", "en"):
            c.get(f"/lang/{lang}")
            r = c.get(f"/practice/room/{room.id}"); html = r.get_data(as_text=True)
            assert r.status_code == 200
            for bit in ("room-calm", "data-r-ask", "data-r-yes", "data-v-bar", "data-v-icons", "data-v-micnote", "data-v-hand", "data-room-guide"):
                assert bit in html, (bit, email)
            assert f'data-mics="{"true" if mics else "false"}"' in html and ("data-v-muteall" in html) is mics
            assert f'data-manage="{"true" if manage else "false"}"' in html
            assert "voice.mic" not in html and "voice.hand_ask" not in html
        base = f"/practice/room/{room.id}/voice"
        assert c.post(base + "/join").status_code == 200
        assert c.post(base + "/mics", json={"allow": False}).status_code == (200 if mics else 403)
    assert RoomMember.query.filter_by(room_id=room.id).count() >= 2


def test_a_live_session_belongs_to_the_batchs_trainer(app, client, data):
    from tests.test_partners import _setup, _plan
    p, b, m3 = _setup(app, data)
    _calls, live = _plan(client, p, b)
    live.publish_at = utcnow() - timedelta(hours=2)
    live.live_session.starts_at = utcnow() - timedelta(minutes=5)
    db.session.commit()
    login(client, "member@t.dev")
    client.get(f"/courses/live/{live.id}")
    room = PracticeRoom.query.filter_by(kind="live", batch_id=b.id).one()
    trainer = b.instructor.user_id if b.instructor else None
    assert room.host_id == (trainer or data["member"])


def test_each_members_connection_is_shown(app, data):
    room, base, ph, pg, host, guest, sh, sg = _call(app, data)
    assert ph()["peers"][0]["net"] is None                               # not measured yet
    pg("&net=62"); assert ph()["peers"][0]["net"] == 62
    pg("&net=900"); assert ph()["peers"][0]["net"] == 100
    pg("&net=x"); assert ph()["peers"][0]["net"] is None
    pg("&net=90")
    VoicePeer.query.filter_by(user_id=data["member2"]).one().last_seen = utcnow() - timedelta(seconds=12)
    db.session.commit()
    assert ph()["peers"][0]["net"] == 15                                 # her page stopped answering
    guest.post(base + "/join")
    assert ph()["peers"][0]["net"] is None
