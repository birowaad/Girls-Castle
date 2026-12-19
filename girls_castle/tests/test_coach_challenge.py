"""Speaking-coach practice inside a challenge: limited by the minutes the admin set, the conversation is sent to the
trainer when time is up, her real minutes go into her hours, and the course achievement level appears once every
task of the course is done. Free practice with the coach stays unlimited (tests/test_coach.py)."""
from datetime import date, timedelta
from unittest import mock

from app.extensions import db
from app.models import (Challenge, ChallengeEntry, CoachMessage, Enrollment, Notification, CourseModule, Lesson,
                        LessonProgress)
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh


def _coach_challenge(data, **kw):
    d = dict(skill="pronunciation", period="weekly", title_en="Talk about your city", title_ar="تحدثي عن مدينتك",
             task_en="Describe your city to the coach", starts_on=date.today(), ends_on=date.today() + timedelta(days=6),
             is_published=True, coach_minutes=5, trainer_id=data["trainer"])
    d.update(kw)
    c = Challenge(**d)
    db.session.add(c)
    db.session.commit()
    return c


def _member(app, email="member@t.dev"):
    m = Fresh(app.test_client()); login(m, email)
    return m


def test_admin_sets_coach_minutes(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    a.post("/admin/challenges", data={"skill": "shadowing", "period": "weekly", "title_ar": "ظل", "title_en": "Shadow",
                                      "starts_on": date.today().isoformat(), "coach_minutes": "10", "is_published": "1"})
    assert Challenge.query.one().coach_minutes == 10
    assert 'name="coach_minutes"' in a.get("/admin/challenges").get_data(as_text=True)


def test_coach_challenge_flow_sends_transcript_and_counts_minutes(app, data):
    c = _coach_challenge(data)
    m = _member(app)
    page = m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    assert f"/learning/challenges/{c.id}/coach/start" in page
    assert m.post(f"/learning/challenges/{c.id}/coach/start").status_code == 302
    e = ChallengeEntry.query.one()
    assert e.coach_running and e.status == "joined"
    html = m.get(f"/learning/challenges/{c.id}/coach").get_data(as_text=True)
    assert "data-left=" in html and "data-finish=" in html
    d = m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "My city is Khartoum. It is by the Nile."}).json
    assert d["reply"] and 0 < d["left"] <= 300
    m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "People like tea in the evening."})
    # three minutes later she presses "Finish and send now"
    e.coach_started_at = utcnow() - timedelta(minutes=3); db.session.commit()
    r = m.post(f"/learning/challenges/{c.id}/coach/finish", headers={"Accept": "application/json"})
    assert r.json["next"].endswith("#coach")
    e = ChallengeEntry.query.one()
    assert e.status == "done" and e.done_at and 170 <= e.coach_seconds <= 190
    assert "Khartoum" in e.coach_transcript and "Coach:" in e.coach_transcript
    assert e.practice_minutes() == 3                       # her real minutes (the challenge has no fixed number)
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.challenge_entry").count() == 1
    from app.journey import practice_time
    from app.models import User
    assert practice_time(db.session.get(User, data["member"]))["total"] >= 3
    # no second session, and the trainer sees the conversation
    m.post(f"/learning/challenges/{c.id}/coach/start")
    assert ChallengeEntry.query.one().coach_seconds == e.coach_seconds
    t = _member(app, "trainer@t.dev")
    assert "Khartoum" in t.get(f"/learning/challenges/{c.id}").get_data(as_text=True)


def test_time_limit_is_enforced_on_the_server(app, data):
    c = _coach_challenge(data, coach_minutes=3)
    m = _member(app)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "Hello coach, I am ready."})
    e = ChallengeEntry.query.one()
    e.coach_started_at = utcnow() - timedelta(minutes=4); db.session.commit()
    d = m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "One more answer after the time"}).json
    assert d["time_up"]
    assert CoachMessage.query.filter_by(role="member").count() == 1
    # she left the page: opening the challenge sends what she said and counts the full 3 minutes
    m.get(f"/learning/challenges/{c.id}")
    e = ChallengeEntry.query.one()
    assert e.coach_seconds == 180 and e.status == "done"


def test_no_answer_means_nothing_sent(app, data):
    c = _coach_challenge(data)
    m = _member(app)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    m.post(f"/learning/challenges/{c.id}/coach/finish")
    e = ChallengeEntry.query.one()
    assert e.coach_started_at is None and e.coach_seconds is None and e.status == "joined"


def test_fixed_minutes_win_over_coach_time(app, data):
    c = _coach_challenge(data, minutes=20)
    m = _member(app)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "A short answer"})
    m.post(f"/learning/challenges/{c.id}/coach/finish")
    assert ChallengeEntry.query.one().practice_minutes() == 20


def test_course_achievement_level_after_all_tasks(app, data):
    from app.achievement import course_progress
    from app.models import User
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()
    mod = CourseModule(program_id=data["program"], title_en="Week 1", title_ar="الأسبوع 1")
    db.session.add(mod); db.session.flush()
    lesson = Lesson(module_id=mod.id, kind="video", title_en="Intro", title_ar="مقدمة")
    task = Lesson(module_id=mod.id, kind="task", title_en="Say it", title_ar="قوليها")
    db.session.add_all([lesson, task]); db.session.commit()
    c = _coach_challenge(data, program_id=data["program"])
    user = db.session.get(User, data["member"])
    p = course_progress(user, data["program"])
    assert p["total"] == 3 and p["done"] == 0 and not p["complete"] and p["level"] is None
    m = _member(app)
    assert "ach-card" in m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "I practise every day."})
    m.post(f"/learning/challenges/{c.id}/coach/finish")
    for x in (lesson, task):
        db.session.add(LessonProgress(user_id=user.id, lesson_id=x.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    p = course_progress(user, data["program"])
    assert p["complete"] and p["percent"] == 100 and p["level"] == "gold" and p["coach_minutes"] >= 1
    html = m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    assert "ach-gold" in html


def test_late_challenges_lower_the_level(app):
    from app.achievement import level_for
    assert level_for(1.0) == "gold" and level_for(0.7) == "silver" and level_for(0.2) == "bronze"
