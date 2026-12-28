"""Tower 2 free courses (Phonetics, Shadowing): open without a seat, study alone or in a 25-minute group session,
congratulations + tower-labelled achievement after a lesson, admin schedule and distinguished members, and the light
screen sharing in course session rooms."""
from datetime import timedelta

from app.extensions import db
from app.models import (Program, CourseModule, Lesson, LessonProgress, Event, EventTemplate, PracticeRoom, RoomScreen,
                        VoiceSession, RoomMember)
from app.models.base import utcnow
from app import tower2_courses as t2c
from tests.test_voice import Fresh, login

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


def _free_course(slug="phonetics"):
    p = Program(slug=slug, name_en="Phonetics course", name_ar="كورس الصوتيات", levels="A1-A2,B1-B2,B2-C1", tower=2)
    m = CourseModule(program=p, title_en="Unit 1", title_ar="الوحدة 1")
    ls1 = Lesson(module=m, kind="reading", title_en="The schwa", title_ar="صوت الشوا", body_en="Read", position=0)
    ls2 = Lesson(module=m, kind="reading", title_en="Long vowels", title_ar="الحروف الطويلة", position=1)
    db.session.add_all([p, m, ls1, ls2])
    db.session.commit()
    return p, ls1, ls2


def test_free_course_opens_without_a_seat_and_leaves_tower1_list(app, data):
    p, ls1, _ = _free_course()
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    first = c.get(f"/courses/{p.slug}?lang=en").get_data(as_text=True)
    assert "Start this course" in first and "How would you like to study?" not in first   # she starts it first
    assert c.get(f"/courses/lesson/{ls1.id}").status_code == 302
    c.post(f"/courses/{p.slug}/join")
    html = c.get(f"/courses/{p.slug}?lang=en").get_data(as_text=True)
    assert "Phonetics course" in html and "How would you like to study?" in html and "Study it alone" in html
    assert c.get(f"/courses/lesson/{ls1.id}").status_code == 200
    assert c.get("/courses/speaking-course").status_code == 302              # Tower 1 still needs a paid seat
    listing = c.get("/programs/?lang=en").get_data(as_text=True)
    assert "Phonetics course" not in listing and "Speaking Course" in listing
    assert c.get(f"/programs/{p.slug}").headers["Location"].endswith(f"/courses/{p.slug}")
    learn = c.get("/learning/?lang=en").get_data(as_text=True)
    assert 'id="t2-courses"' in learn and "Phonetics course" in learn and "Start the course" in learn


def test_lesson_done_shows_congratulations_and_tower_in_profile(app, data):
    p, ls1, ls2 = _free_course()
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    c.post(f"/courses/{p.slug}/join")
    r = c.post(f"/courses/lesson/{ls1.id}/progress", data={"status": "completed"})
    assert "/courses/well-done?lesson=" in r.headers["Location"]
    html = c.get(r.headers["Location"] + "&lang=en").get_data(as_text=True)
    assert "Tower 2" in html and "#together" in html                         # the free course's tower, and "discuss it"
    j = c.post(f"/courses/lesson/{ls2.id}/progress", json={"status": "completed"}).get_json()
    assert "done_url" in j
    assert "done_url" not in c.post(f"/courses/lesson/{ls2.id}/progress", json={"status": "completed"}).get_json()
    from app.models import User
    log = t2c.achievement_log(db.session.get(User, data["member"]))
    assert [r["tower"] for r in log[:2]] == [2, 2] and {r["title"] for r in log[:2]} == {"The schwa", "Long vowels"}
    prof = c.get(f"/my-castle/members/{data['member']}?lang=en").get_data(as_text=True)
    assert 'id="weekly"' in prof and "This week: 2" in prof and "The schwa" not in prof      # a chart, not a list
    a = Fresh(app.test_client()); login(a, "admin@t.dev")                                    # the team can open the list
    prof = a.get(f"/my-castle/members/{data['member']}?lang=en").get_data(as_text=True)
    assert 'id="achievement-log"' in prof and "Achievement log" in prof and "Tower 2 · 2" in prof


def test_only_the_trainer_schedules_a_25_minute_session(app, data):
    p, ls1, _ = _free_course()
    when = (utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    assert "Schedule a session" not in m.get(f"/courses/lesson/{ls1.id}?lang=en").get_data(as_text=True)
    assert m.post(f"/courses/{p.slug}/session", data={"starts_at": when, "tzo": "0"}).status_code == 403  # members: no
    assert Event.query.filter_by(program_id=p.id).count() == 0
    c = Fresh(app.test_client()); login(c, "trainer@t.dev")
    assert "Schedule a session" in c.get(f"/courses/lesson/{ls1.id}?lang=en").get_data(as_text=True)
    r = c.post(f"/courses/{p.slug}/session", data={"starts_at": when, "tzo": "0", "lesson_id": ls1.id})
    assert r.status_code == 302 and "/events/" in r.headers["Location"]
    ev = Event.query.filter_by(program_id=p.id).one()
    assert ev.duration_minutes == 25 and ev.lesson_id == ls1.id and ev.room_id and ev.event_type == "study"
    assert len(ev.rsvps) == 1
    other = Fresh(app.test_client()); login(other, "member2@t.dev")
    other.post(f"/courses/{p.slug}/join")
    html = other.get(f"/courses/lesson/{ls1.id}?lang=en").get_data(as_text=True)
    assert f"/events/{ev.id}" in html and "Upcoming sessions with the trainer" in html
    detail = other.get(f"/events/{ev.id}?lang=en").get_data(as_text=True)
    assert "Tower 2" in detail and "Phonetics course" in detail
    bad = c.post(f"/courses/{p.slug}/session", data={"starts_at": "2020-01-01T10:00", "tzo": "0"})
    assert Event.query.filter_by(program_id=p.id).count() == 1 and bad.status_code == 302
    assert c.post("/courses/speaking-course/session", data={"starts_at": when}).status_code == 403   # Tower 1: no


def test_admin_creates_courses_schedule_and_sees_distinguished(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    assert "Create the Phonetics and Shadowing courses" in a.get("/admin/tower2?lang=en").get_data(as_text=True)
    a.post("/admin/tower2/setup", data={"what": "courses"})
    slugs = {p.slug for p in Program.query.filter_by(tower=2)}
    assert slugs == {"phonetics", "shadowing"}
    a.post("/admin/tower2/setup", data={"what": "schedule"})
    tpls = EventTemplate.query.filter(EventTemplate.program_id.isnot(None)).all()
    assert len(tpls) == 2 and all(t.duration_minutes == 25 and t.is_active for t in tpls)
    evs = Event.query.filter(Event.program_id.isnot(None)).all()
    assert evs and all(e.duration_minutes == 25 and e.room.ends_at for e in evs)   # 2 slots a week each
    a.post("/admin/tower2/setup", data={"what": "schedule"})
    assert EventTemplate.query.filter(EventTemplate.program_id.isnot(None)).count() == 2   # safe to press again
    # the member who finished lessons and joined a session ranks first
    p = Program.query.filter_by(slug="phonetics").one()
    ls = Lesson(module=p.modules[0], kind="reading", title_en="Sounds", title_ar="الأصوات")
    db.session.add(ls); db.session.flush()
    db.session.add(LessonProgress(user_id=data["member"], lesson_id=ls.id, status="completed", completed_at=utcnow()))
    ev = evs[0]
    db.session.add(VoiceSession(user_id=data["member"], room_id=ev.room_id, sid="t2a", started_at=utcnow(),
                                last_beat=utcnow(), seconds=10 * 60))
    db.session.add(VoiceSession(user_id=data["member2"], room_id=ev.room_id, sid="t2b", started_at=utcnow(),
                                last_beat=utcnow(), seconds=60))       # one minute: does not count
    db.session.commit()
    html = a.get("/admin/tower2?lang=en").get_data(as_text=True)
    assert "Distinguished members in Tower 2" in html and "Sara Member" in html and "Mona Member" not in html
    rows = t2c.candidates(utcnow() - timedelta(days=1), utcnow() + timedelta(minutes=1))
    assert rows[0]["lessons"] == 1 and rows[0]["sessions"] == 1 and rows[0]["score"] == 5
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    assert m.get("/admin/tower2").status_code in (302, 403)


def _session_room(data, p):
    ev = t2c.create_session(db.session.get(__import__("app.models", fromlist=["User"]).User, data["member"]), p,
                            utcnow() + timedelta(minutes=1))
    db.session.commit()
    return db.session.get(PracticeRoom, ev.room_id)


def test_light_screen_share(app, data):
    p, _, _ = _free_course()
    room = _session_room(data, p)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    page = a.get(f"/practice/room/{room.id}?lang=en").get_data(as_text=True)
    assert "data-screen" in page and "Light screen sharing" in page and "screen-lite.js" in page
    b.get(f"/practice/room/{room.id}")
    base = f"/practice/room/{room.id}/screen"
    assert b.get(base + "/state").get_json()["on"] is False
    assert a.post(base, data=JPEG, content_type="image/jpeg").get_json()["v"] == 1
    st = b.get(base + "/state").get_json()
    assert st == {"on": True, "v": 1, "mine": False, "who": "Sara", "sample": 3, "player": {"on": False}}
    img = b.get(base + ".jpg?v=1")
    assert img.data == JPEG and img.headers["Content-Type"] == "image/jpeg"
    assert a.post(base, data=b"", content_type="image/jpeg").get_json()["v"] == 1     # keep-alive, same picture
    assert b.post(base, data=JPEG, content_type="image/jpeg").status_code == 409     # one sharer at a time
    assert a.post(base, data=b"GIF89a", content_type="image/gif").status_code == 415
    assert a.post(base, data=b"\xff\xd8" + b"0" * (301 * 1024), content_type="image/jpeg").status_code == 413
    a.post(base + "/stop")
    assert b.get(base + "/state").get_json()["on"] is False
    assert b.post(base, data=JPEG, content_type="image/jpeg").get_json()["v"] == 2   # now she can share
    # stale share ends by itself
    sc = db.session.get(RoomScreen, room.id); sc.updated_at = utcnow() - timedelta(minutes=2); db.session.commit()
    assert a.get(base + "/state").get_json()["on"] is False


def test_screen_share_in_ordinary_rooms_for_members_inside(app, data):
    plain = PracticeRoom(title="Chat", host_id=data["member"], capacity=4)
    db.session.add(plain); db.session.flush()
    db.session.add(RoomMember(room_id=plain.id, user_id=data["member"], last_seen=utcnow()))
    db.session.commit()
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    assert "data-screen" in a.get(f"/practice/room/{plain.id}").get_data(as_text=True)
    assert a.post(f"/practice/room/{plain.id}/screen", data=JPEG, content_type="image/jpeg").status_code == 200
    assert b.post(f"/practice/room/{plain.id}/screen", data=JPEG, content_type="image/jpeg").status_code == 403   # not in it


def test_generated_events_keep_the_course(app, data):
    p, _, _ = _free_course()
    db.session.add(EventTemplate(title="Practice", local_time="21:00", weekdays="0,1,2,3,4,5,6", duration_minutes=25,
                                 host_id=data["admin"], program_id=p.id))
    db.session.commit()
    from app.events.generate import generate
    assert generate(3) >= 2
    assert all(e.program_id == p.id for e in Event.query.all() if e.template_id)
    assert t2c.upcoming_sessions(p)
