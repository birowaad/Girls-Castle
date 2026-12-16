"""At the end of each session her minutes are added to her practice time and shown on her profile."""
from datetime import timedelta

from app.extensions import db
from app.journey import practice_time, recent_practice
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
    rec = recent_practice(user)
    assert rec[0]["minutes"] == 23 and rec[0]["kind"] == "room"
    # her profile lists it under "latest added to my hours"
    html = a.get(f"/my-castle/members/{data['member']}").get_data(as_text=True)
    assert "journey-recent" in html and "+23" in html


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
    assert recent_practice(user)[0]["kind"] == "lesson"
