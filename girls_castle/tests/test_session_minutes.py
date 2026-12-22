"""At the end of each session her minutes are added to her practice time and shown on her profile."""
from datetime import timedelta

from app.extensions import db
from app.journey import practice_time, minutes_by_kind
from app.models import User, VoiceSession, Attendance, Session, Event
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh, _room


def test_leaving_the_call_reports_added_minutes_and_total(app, data):
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    b.post(f"/practice/room/{room.id}/voice/join")
    row = VoiceSession.query.filter_by(user_id=data["member"], sid=ja["sid"]).one()
    row.seconds = 23 * 60 + 10; db.session.commit()
    res = a.post(f"/practice/room/{room.id}/voice/leave", json={"sid": ja["sid"]}).get_json()
    assert res["added"] == 23 and res["total"] == 23 and "23" in res["text"]
    user = db.session.get(User, data["member"])
    assert practice_time(user)["total"] == 23
    assert minutes_by_kind(user) == [("room", 23)]
    # her profile shows the minutes, never the name of the room
    html = a.get(f"/my-castle/members/{data['member']}?lang=en").get_data(as_text=True)
    assert "<dt>Practice with members</dt><dd>23 min</dd>" in html and room.title not in html


def test_profile_shows_minutes_without_session_or_event_names(app, data):
    user = db.session.get(User, data["member"])
    now = utcnow()
    s = db.session.get(Session, data["session"])
    s.title, s.starts_at, s.duration_minutes = "Lesson name", now - timedelta(hours=3), 40
    db.session.add(Attendance(session_id=s.id, user_id=user.id, status="present"))
    db.session.add(Event(title="Event name", kind="online", starts_at=now - timedelta(hours=5), duration_minutes=25,
                         created_by_id=user.id))
    room = _room(data)
    db.session.add(Event(title="Club name", kind="practice", starts_at=now - timedelta(hours=6), duration_minutes=30,
                         created_by_id=data["trainer"], room_id=room.id, program_id=data["program"]))
    # two calls of 10.5 minutes: 21 in total, nothing lost to rounding
    for sid in ("a", "b"):
        db.session.add(VoiceSession(user_id=user.id, room_id=room.id, sid=sid, seconds=630, started_at=now, last_beat=now))
    db.session.commit()
    kinds = dict(minutes_by_kind(user))
    assert kinds == {"lesson": 40, "event": 46} and sum(kinds.values()) == practice_time(user)["total"]
    for who in ("member@t.dev", "member2@t.dev", "admin@t.dev"):
        c = Fresh(app.test_client()); login(c, who)
        html = c.get(f"/my-castle/members/{user.id}?lang=en").get_data(as_text=True)
        assert "Events summary" in html
        for name in ("Lesson name", "Event name", "Club name", room.title):
            assert name not in html, (who, name)
        assert ("Minutes by type" in html) == (who != "member2@t.dev")      # her time stays private


def test_alone_in_call_adds_nothing(app, data):
    room = _room(data)
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    res = a.post(f"/practice/room/{room.id}/voice/leave", json={"sid": ja["sid"]}).get_json()
    assert res["added"] == 0 and res["text"] == ""


def test_live_lesson_counts_once_it_has_ended(app, data):
    user = db.session.get(User, data["member"])
    s = db.session.get(Session, data["session"])
    s.starts_at, s.duration_minutes = utcnow() - timedelta(minutes=30), 60      # still running
    db.session.add(Attendance(session_id=s.id, user_id=user.id, status="present")); db.session.commit()
    assert practice_time(user)["total"] == 0
    s.starts_at = utcnow() - timedelta(minutes=70); db.session.commit()       # ended
    assert practice_time(user)["total"] == 60
    assert dict(minutes_by_kind(user))["lesson"] == 60


def test_leaving_the_call_opens_the_end_of_session_screen(app, data):
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    b.post(f"/practice/room/{room.id}/voice/join")
    row = VoiceSession.query.filter_by(user_id=data["member"], sid=ja["sid"]).one()
    row.seconds = 65 * 60; db.session.commit()
    res = a.post(f"/practice/room/{room.id}/voice/leave", json={"sid": ja["sid"]}).get_json()
    assert res["summary_url"].endswith("/practice/well-done")
    html = a.get("/practice/well-done").get_data(as_text=True)
    user = db.session.get(User, data["member"])
    assert user.full_name.split()[0] in html
    assert "done-added" in html and "Voice test" in html
    assert "done-new" in html     # the 1-hour badge was earned by this session


def test_no_screen_when_nothing_counted(app, data):
    room = _room(data)
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    res = a.post(f"/practice/room/{room.id}/voice/leave", json={"sid": ja["sid"]}).get_json()
    assert "summary_url" not in res
    r = a.get("/practice/well-done")
    assert r.status_code == 302 and r.headers["Location"].endswith("/practice/")


def test_leave_button_goes_to_the_screen(app, data):
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    b.post(f"/practice/room/{room.id}/voice/join")
    row = VoiceSession.query.filter_by(user_id=data["member"], sid=ja["sid"]).one()
    row.seconds = 12 * 60; db.session.commit()
    r = a.post(f"/practice/room/{room.id}/leave", data={})
    assert r.status_code == 302 and r.headers["Location"].endswith("/practice/well-done")
    assert "+12" in a.get("/practice/well-done").get_data(as_text=True)
