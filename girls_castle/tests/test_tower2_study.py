"""Tower 2 study mode: the first-visit intro card, the self-study timer (minutes in the profile, honest limits,
no points for minutes), real attendance for course-session points, and no Telegram links for the free courses."""
from datetime import timedelta

from app.extensions import db
from app.models import StudySession, User, Event, EventRSVP, PracticeRoom, VoiceSession
from app.models.base import utcnow
from app import study, journey
from tests.test_voice import Fresh, login
from tests.test_tower2_courses import _free_course


def _back(sid, minutes):
    """Pretend her timer was started `minutes` ago."""
    s = db.session.get(StudySession, sid)
    s.started_at = utcnow() - timedelta(minutes=minutes)
    db.session.commit()


def test_intro_card_shows_once_then_a_link(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    html = c.get("/learning/?lang=en").get_data(as_text=True)
    assert 'id="t2-intro"' in html and "How studying works in Tower 2" in html and "specialist trainer" in html
    assert "How do I study here?" not in html
    c.post("/learning/intro-seen")
    html = c.get("/learning/?lang=en").get_data(as_text=True)
    assert 'id="t2-intro"' not in html and "How do I study here?" in html
    assert 'id="t2-intro"' in c.get("/learning/?how=1&lang=en").get_data(as_text=True)


def test_no_telegram_link_before_the_courses_exist(app, data):
    app.config["TELEGRAM_CHANNEL_URL"] = "https://t.me/example_channel"
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    html = c.get("/learning/?lang=en").get_data(as_text=True)
    section = html[html.index('id="t2-courses"'):html.index('id="t2-courses"') + 3000]
    assert "Opening inside the platform soon" in section and "t.me" not in section and "Open the course" not in section


def test_self_study_minutes_go_to_profile_without_points(app, data):
    p, ls1, _ = _free_course()
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    assert c.post(f"/courses/lesson/{ls1.id}/study/start", json={}).status_code == 403   # "Start this course" first
    c.post(f"/courses/{p.slug}/join")
    html = c.get(f"/courses/lesson/{ls1.id}?lang=en").get_data(as_text=True)
    assert 'id="study-timer"' in html and "Start studying now" in html
    user = db.session.get(User, data["member"])
    before = journey.points(journey.contribution(user))
    sid = c.post(f"/courses/lesson/{ls1.id}/study/start", json={}).get_json()["sid"]
    _back(sid, 25)
    out = c.post(f"/courses/study/{sid}/finish", json={"seconds": 20 * 60}).get_json()
    assert out["minutes"] == 20 and out["reason"] == "ok" and out["course_total"] == 20
    assert c.post(f"/courses/study/{sid}/finish", json={"seconds": 999}).get_json()["reason"] == "closed"  # once
    assert journey.practice_time(user)["total"] >= 20
    stats = journey.contribution(user)
    assert stats["study_minutes"] == 20 and journey.points(stats) == before           # minutes earn no points
    assert any(r["kind"] == "study" and r["minutes"] == 20 for r in journey.recent_practice(user))
    from app.tower2_courses import achievement_log
    assert any(r["kind"] == "study" and r["tower"] == 2 for r in achievement_log(user))
    learn = c.get("/learning/?lang=en").get_data(as_text=True)
    assert "You studied alone in this course" in learn
    # points still come from completing the lesson
    c.post(f"/courses/lesson/{ls1.id}/progress", data={"status": "completed"})
    assert journey.points(journey.contribution(user)) > before


def test_timer_rules(app, data):
    p, ls1, ls2 = _free_course()
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    c.post(f"/courses/{p.slug}/join")
    # the browser cannot claim more than the real time on the server
    sid = c.post(f"/courses/lesson/{ls1.id}/study/start", json={}).get_json()["sid"]
    _back(sid, 4)
    assert c.post(f"/courses/study/{sid}/finish", json={"seconds": 3600}).get_json()["minutes"] == 4
    # under 3 minutes counts nothing
    sid = c.post(f"/courses/lesson/{ls1.id}/study/start", json={}).get_json()["sid"]
    _back(sid, 10)
    out = c.post(f"/courses/study/{sid}/finish", json={"seconds": 120}).get_json()
    assert out["minutes"] == 0 and out["reason"] == "short"
    # a new timer closes the old one without minutes
    old = c.post(f"/courses/lesson/{ls1.id}/study/start", json={}).get_json()["sid"]
    new = c.post(f"/courses/lesson/{ls2.id}/study/start", json={}).get_json()["sid"]
    _back(old, 30); _back(new, 80)
    assert c.post(f"/courses/study/{old}/finish", json={"seconds": 1500}).get_json()["reason"] == "closed"
    # the daily limit per course (60): 4 already counted today, so at most 56 more
    out = c.post(f"/courses/study/{new}/finish", data={"seconds": 80 * 60}).get_json()   # beacon (form) works too
    assert out["minutes"] == 56 and out["reason"] == "cap" and out["today_left"] == 0
    assert study.course_minutes(data["member"])[p.id] == 60
    # someone else's timer cannot be finished
    sid = c.post(f"/courses/lesson/{ls1.id}/study/start", json={}).get_json()["sid"]
    o = Fresh(app.test_client()); login(o, "member2@t.dev")
    o.post(f"/courses/{p.slug}/join")
    assert o.post(f"/courses/study/{sid}/finish", json={"seconds": 600}).get_json()["reason"] == "closed"
    # Tower 1 lessons have no self-study timer
    from app.models import Lesson, Program, CourseModule
    t1 = Program(slug="t1-course", name_en="Paid", name_ar="مدفوع", levels="A1-A2", tower=1)
    mod = CourseModule(program=t1, title_en="U", title_ar="و")
    t1_lesson = Lesson(module=mod, kind="reading", title_en="L", title_ar="د")
    db.session.add_all([t1, mod, t1_lesson]); db.session.commit()
    assert c.post(f"/courses/lesson/{t1_lesson.id}/study/start", json={}).status_code == 404


def test_course_session_points_need_real_attendance(app, data):
    p, ls1, _ = _free_course()
    room = PracticeRoom(title="Phonetics session", capacity=10, host_id=data["trainer"], duration_minutes=25)
    db.session.add(room); db.session.flush()
    ev = Event(kind="practice", title="Phonetics session", starts_at=utcnow() - timedelta(hours=1), duration_minutes=25,
               capacity=10, created_by_id=data["trainer"], room_id=room.id, program_id=p.id)
    db.session.add(ev); db.session.flush()
    db.session.add_all([EventRSVP(event_id=ev.id, user_id=data["member"]), EventRSVP(event_id=ev.id, user_id=data["member2"])])
    db.session.add(VoiceSession(user_id=data["member"], room_id=room.id, sid="s1", started_at=utcnow() - timedelta(minutes=50),
                                last_beat=utcnow(), seconds=12 * 60))
    db.session.commit()
    came = journey.contribution(db.session.get(User, data["member"]))
    signed_only = journey.contribution(db.session.get(User, data["member2"]))
    assert came["events"] == 1 and signed_only["events"] == 0
