"""Practice rooms: the optional camera, screen sharing in every room, and watching a lesson together."""
from datetime import timedelta

from app.extensions import db
from app.models import (CourseModule, Lesson, LessonFile, PracticeRoom, Program, RoomMember, RoomPlayer, VoicePeer,
                        CourseJoin)
from app.models.base import utcnow
from app.towers import save_open_towers
from tests.test_voice import Fresh, login, _room
from tests.test_voice_sfu import fake  # noqa: F401

YT = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"


def _two(app):
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    return a, b


def _lesson(program, video=YT, **kw):
    m = CourseModule(program=program, title_en="M", title_ar="م")
    ls = Lesson(module=m, title_en="Weather talk", title_ar="حديث الطقس", video_url=video, **kw)
    db.session.add_all([m, ls]); db.session.commit()
    return ls


def _free(data):
    p = Program(slug="shadowing", name_en="Shadowing", name_ar="شادوينق", levels="A1-A2", tower=2, is_published=True)
    db.session.add(p); db.session.flush()
    db.session.add(CourseJoin(user_id=data["member"], program_id=p.id))
    return p


def _state(c, room):
    return c.get(f"/practice/room/{room.id}/screen/state").get_json()["player"]


def test_camera_is_off_on_join_and_limited(app, data):
    app.config["VIDEO_MAX_CAMS"] = 1
    room = _room(data)
    a, b = _two(app)
    base = f"/practice/room/{room.id}/voice"
    ja, jb = a.post(base + "/join").get_json(), b.post(base + "/join").get_json()
    assert ja["max_cams"] == 1 and jb["peers"][0]["cam"] is False
    assert a.get(f"{base}/poll?sid={ja['sid']}&cam=1&view=1").get_json()["cam"] is True
    got = b.get(f"{base}/poll?sid={jb['sid']}&cam=1").get_json()
    assert got["cam"] is False                                         # the room already has its one camera
    assert got["peers"][0]["cam"] is True and got["peers"][0]["view"] is True
    assert a.get(f"{base}/poll?sid={ja['sid']}&cam=1").get_json()["cam"] is True      # she keeps her place
    a.get(f"{base}/poll?sid={ja['sid']}&cam=0")
    assert b.get(f"{base}/poll?sid={jb['sid']}&cam=1").get_json()["cam"] is True
    b.post(base + "/join")
    assert VoicePeer.query.filter_by(user_id=data["member2"]).first().cam is False    # joining again: off


def test_camera_through_the_media_server(app, data, fake):  # noqa: F811
    room = _room(data)
    a, b = _two(app)
    base = f"/practice/room/{room.id}/voice"
    ja, jb = a.post(base + "/join").get_json(), b.post(base + "/join").get_json()
    push = {"sid": ja["sid"], "sdp": "v=0", "mid": "1", "kind": "cam"}
    assert a.post(base + "/sfu/push", json=push).status_code == 409     # not before the room accepted her camera
    a.get(f"{base}/poll?sid={ja['sid']}&cam=1")
    assert a.post(base + "/sfu/push", json=push).status_code == 200
    peer = b.get(f"{base}/poll?sid={jb['sid']}").get_json()["peers"][0]
    assert peer["cam_pub"] and not peer["pub"]
    r = b.post(base + "/sfu/pull", json={"sid": jb["sid"], "users": [data["member"]], "cams": [data["member"]]}).get_json()
    assert r["map"] == {f"c{data['member']}-{ja['sid']}": {"id": data["member"], "sid": ja["sid"], "cam": True}}
    a.get(f"{base}/poll?sid={ja['sid']}&cam=0")
    assert not b.post(base + "/sfu/pull", json={"sid": jb["sid"], "cams": [data["member"]]}).get_json()["tracks"]


def test_host_plays_a_youtube_video_for_the_room(app, data):
    room = _room(data)
    room.host_id = data["member"]; db.session.commit()
    host, other = _two(app)
    base = f"/practice/room/{room.id}/player"
    assert "data-p-form" in host.get(f"/practice/room/{room.id}").get_data(as_text=True)
    assert "data-p-form" not in other.get(f"/practice/room/{room.id}").get_data(as_text=True)
    assert other.post(base, json={"url": YT}).status_code == 403
    for bad in ("https://evil.example/v.mp4", "javascript:alert(1)", None, 5):
        assert host.post(base, json={"url": bad}).status_code == 400
    p = host.post(base, json={"url": YT}).get_json()["player"]
    assert p["mine"] and p["src"] == "aqz-KE-bpKQ" and not p["playing"]
    r = host.post(base + "/control", json={"v": p["v"], "playing": True, "pos": 30}).get_json()
    pl = db.session.get(RoomPlayer, room.id)
    pl.updated_at -= timedelta(seconds=10); db.session.commit()
    s = _state(other, room)
    assert s["playing"] and not s["mine"] and 40 <= s["pos"] < 43 and s["v"] == r["v"]
    assert host.post(base + "/control", json={"v": p["v"], "playing": False, "pos": 1}).status_code == 409   # old
    assert host.post(base + "/control", json={"v": r["v"], "playing": True, "pos": "x"}).status_code == 400
    assert other.post(base + "/control", json={"v": r["v"], "playing": False, "pos": 1}).status_code == 409
    assert other.post(base + "/stop").status_code == 403
    assert host.post(base + "/stop").status_code == 200 and _state(other, room) == {"on": False}


def test_paid_lessons_stay_in_their_own_course_rooms(app, data):
    paid = _lesson(db.session.get(Program, data["program"]))
    room = _room(data)
    t = Fresh(app.test_client()); login(t, "trainer@t.dev")
    assert t.post(f"/practice/room/{room.id}/player", json={"lesson_id": paid.id}).status_code == 403
    assert "Weather talk" not in t.get(f"/practice/room/{room.id}").get_data(as_text=True)
    live = PracticeRoom(title="Live", host_id=data["trainer"], kind="live", batch_id=data["batch"])
    db.session.add(live); db.session.commit()
    assert "Weather talk" in t.get(f"/practice/room/{live.id}").get_data(as_text=True)
    assert t.post(f"/practice/room/{live.id}/player", json={"lesson_id": paid.id}).status_code == 200


def test_free_lessons_follow_the_open_towers(app, data):
    ls = _lesson(_free(data))
    room = _room(data)
    room.host_id = data["member"]; db.session.commit()
    a, _ = _two(app)
    a.get(f"/practice/room/{room.id}")
    assert a.post(f"/practice/room/{room.id}/player", json={"lesson_id": ls.id}).status_code == 403   # tower 2 closed
    save_open_towers([1, 2]); db.session.commit()
    assert "Weather talk" in a.get(f"/practice/room/{room.id}").get_data(as_text=True)
    assert a.post(f"/practice/room/{room.id}/player", json={"lesson_id": ls.id}).status_code == 200
    ls.publish_at = utcnow() + timedelta(days=1); db.session.commit()
    assert a.post(f"/practice/room/{room.id}/player", json={"lesson_id": ls.id}).status_code == 403   # not out yet


def test_lesson_file_opens_only_while_it_is_on_and_only_in_the_room(app, data, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    save_open_towers([1, 2])
    ls = _lesson(_free(data), video=None)
    from app.storage import get_storage
    src = tmp_path / "x.mp4"; src.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 64)
    get_storage("local").put_file(str(src), "a" * 32 + ".mp4", "video/mp4")
    lf = LessonFile(lesson=ls, kind="video", status="ready", storage="local", key="a" * 32 + ".mp4", mime="video/mp4")
    db.session.add(lf)
    room = _room(data); room.host_id = data["member"]; db.session.commit()
    a, b = _two(app)
    url = f"/practice/room/{room.id}/player/file/{lf.id}"
    b.get(f"/practice/room/{room.id}")
    assert b.get(url).status_code == 404                                # nothing is on
    p = a.post(f"/practice/room/{room.id}/player", json={"lesson_id": ls.id}).get_json()["player"]
    assert p["src"] == url and p["media"] == "video"
    assert b.get(url).status_code == 200                                # she did not start the course; the room covers it
    RoomMember.query.filter_by(room_id=room.id, user_id=data["member2"]).delete(); db.session.commit()
    assert b.get(url).status_code == 403                                # not in the room any more
    a.post(f"/practice/room/{room.id}/player/stop")
    assert a.get(url).status_code == 404
