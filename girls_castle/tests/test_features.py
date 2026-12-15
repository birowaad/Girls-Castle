import io
import json
from datetime import timedelta

from app.extensions import db
from app.models import (PlacementAttempt, PracticeRoom, ChatMessage, Event, EventRSVP, CourseModule, Lesson,
                        LessonProgress, Enrollment, User, MemberAchievement)
from app.models.base import utcnow
from app.placement.scoring import QUESTIONS, TASKS
from tests.conftest import login


def test_placement_scored_on_server(app, client, data):
    login(client, "member@t.dev")
    assert client.get("/placement/").status_code == 200
    from app.placement.bank import BY_ID
    with client.session_transaction() as sess:
        served = sess["pl_form"]["q"]
    answers = [order.index(BY_ID[qid]["a"]) for qid, order in served]
    text = ("Hello my name is Sara and I live in Cairo because my family moved here. First I studied, then I worked. "
            "However I love reading and cooking, so I spend time with friends and my sisters.")
    tasks = [{"transcript": text, "seconds": 30}] * 3
    r = client.post("/placement/submit", data={"answers": json.dumps(answers), "tasks": json.dumps(tasks),
                                               "audio_0": (io.BytesIO(b"fake-audio"), "task0.webm")},
                    content_type="multipart/form-data")
    assert r.status_code == 200 and r.json["ok"]
    a = PlacementAttempt.query.first()
    assert a.quiz_score == 100 and a.speaking_score > 50 and a.suggested_level in ("B1-B2", "B2-C1")
    assert a.audio_list()[0] and a.audio_list()[1] == ""
    assert client.get(r.json["redirect"]).status_code == 200
    assert client.get(f"/placement/audio/{a.id}/0").status_code == 200


def test_placement_client_cannot_fake_quiz(app, client, data):
    login(client, "member@t.dev")
    client.get("/placement/")
    from app.placement.bank import BY_ID
    with client.session_transaction() as sess:
        served = sess["pl_form"]["q"]
    wrong = [next(i for i in range(len(order)) if order[i] != BY_ID[qid]["a"]) for qid, order in served]
    client.post("/placement/submit", data={"answers": json.dumps(wrong), "tasks": "[]"})
    a = PlacementAttempt.query.first()
    assert a.quiz_score < 30 and a.suggested_level == "A1-A2"


def test_placement_privacy_and_trainer_confirm(app, client, data):
    login(client, "member@t.dev")
    client.post("/placement/submit", data={"answers": "[]", "tasks": "[]"})
    a = PlacementAttempt.query.first()
    client.post("/auth/logout"); login(client, "member2@t.dev")
    assert client.get(f"/placement/result/{a.id}").status_code == 403
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    client.post(f"/admin/placements/{a.id}/confirm", data={"level": "B2-C1"})
    assert db.session.get(User, data["member"]).profile.english_level == "B2-C1"


def test_practice_room_chat_and_breakouts(app, client, data):
    login(client, "member@t.dev")
    client.post("/practice/new", data={"title": "Small talk", "capacity": 8})
    room = PracticeRoom.query.first()
    assert room.host_id == data["member"]
    client.post(f"/practice/room/{room.id}/messages", json={"body": "Hello everyone!"})
    client.post("/auth/logout"); login(client, "member2@t.dev")
    assert client.get(f"/practice/room/{room.id}").status_code == 200
    msgs = client.get(f"/practice/room/{room.id}/messages?after=0").json
    assert msgs["messages"][0]["body"] == "Hello everyone!" and len(msgs["members"]) == 2
    assert client.post(f"/practice/room/{room.id}/split", data={"count": 2}).status_code == 403  # not host
    client.post("/auth/logout"); login(client, "member@t.dev")
    client.post(f"/practice/room/{room.id}/split", data={"count": 2})
    db.session.refresh(room)
    assert len(room.breakouts) == 2 and sum(len(b.members) for b in room.breakouts) == 2


def test_chat_requires_membership(app, client, data):
    login(client, "member@t.dev")
    client.post("/practice/new", data={"title": "Private-ish", "capacity": 2})
    room = PracticeRoom.query.first()
    client.post("/auth/logout"); login(client, "member2@t.dev")
    assert client.post(f"/practice/room/{room.id}/messages", json={"body": "hi"}).status_code == 403


def test_member_schedules_event_and_rsvp(app, client, data):
    login(client, "member@t.dev")
    start = (utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    client.post("/events/new", data={"title": "My favourite place", "starts_at": start, "category": "lifestyle", "capacity": 2})
    ev = Event.query.first()
    assert ev and ev.kind == "practice" and ev.room_id and len(ev.rsvps) == 1
    client.post("/auth/logout"); login(client, "member2@t.dev")
    client.post(f"/events/{ev.id}/rsvp")
    assert EventRSVP.query.filter_by(event_id=ev.id).count() == 2
    login(client, "admin@t.dev")


def test_member_cannot_make_official_event(app, client, data):
    login(client, "member@t.dev")
    start = (utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    client.post("/events/new", data={"title": "Official?", "starts_at": start, "kind": "official"})
    assert Event.query.first().kind == "practice"


def _course(data):
    from app.models import Program
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    v = Lesson(module=m, kind="video", title_en="Intro", title_ar="مقدمة", video_url="https://youtu.be/aqz-KE-bpKQ", position=1)
    t = Lesson(module=m, kind="task", title_en="Task", title_ar="مهمة", position=2)
    db.session.add_all([m, v, t]); db.session.commit()
    return v.id, t.id


def test_course_progress_updates(app, client, data):
    v, tk = _course(data)
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()
    login(client, "member@t.dev")
    assert client.get(f"/courses/lesson/{v}").status_code == 200
    client.post(f"/courses/lesson/{v}/progress", json={"status": "started", "seconds": 5})
    assert LessonProgress.query.filter_by(lesson_id=v).first().status == "started"
    client.post(f"/courses/lesson/{v}/progress", json={"status": "completed", "seconds": 300})
    assert client.post(f"/courses/lesson/{tk}/progress", json={"status": "completed"}).status_code == 400
    client.post(f"/courses/lesson/{tk}/submit", data={"submission": "My five sentences..."})
    assert LessonProgress.query.filter_by(user_id=data["member"], status="completed").count() == 2
    html = client.get("/my-castle/").get_data(as_text=True)
    assert "2 of 2" in html


def test_course_locked_without_enrollment(app, client, data):
    v, _ = _course(data)
    login(client, "member2@t.dev")
    assert client.get(f"/courses/lesson/{v}").status_code == 403


def test_trainer_adds_content_only_to_own_program(app, client, data):
    login(client, "trainer@t.dev")
    r = client.post(f"/admin/programs/{data['program']}/content", data={"action": "module", "title_en": "W1", "title_ar": "أ1"})
    assert r.status_code == 302 and CourseModule.query.count() == 1
    from app.models import Program
    other = Program.query.filter_by(slug="debate-club").first()
    assert client.get(f"/admin/programs/{other.id}/content").status_code == 403
