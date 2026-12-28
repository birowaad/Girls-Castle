"""Speaking-coach practice inside a challenge: the minutes the admin set are the GOAL. Reaching it (or ending earlier)
counts the achievement and sends the conversation to the trainer; she may keep talking, with no reply limit, until she
ends. Her real minutes go into her hours, and the course achievement level appears once every task of the course is
done. Free practice with the coach stays unlimited (tests/test_coach.py)."""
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
    assert r.json["next"] == f"/courses/well-done?challenge={c.id}"     # the congratulation screen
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


def test_goal_counts_then_she_keeps_talking_until_she_ends(app, data):
    c = _coach_challenge(data, coach_minutes=3)
    m = _member(app)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    d = m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "Hello coach, I am ready."}).json
    assert not d.get("achieved") and d["left"] > 0
    e = ChallengeEntry.query.one()
    e.coach_started_at = utcnow() - timedelta(minutes=3, seconds=5); db.session.commit()
    # the goal is reached with this answer: achievement + congratulation data, but the chat stays open
    d = m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "One more answer after the goal"}).json
    assert d["achieved"] and d["minutes"] == 3 and d["today"] >= 1 and d["reply"]
    assert d["summary_url"] == f"/courses/well-done?challenge={c.id}"
    e = ChallengeEntry.query.one()
    assert e.status == "done" and e.coach_achieved and e.coach_running and e.coach_seconds >= 180
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.challenge_entry").count() == 1
    # no reply limit after the goal
    for i in range(6):
        d = m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": f"Extra answer number {i}"}).json
        assert d["reply"] and not d.get("achieved") and not d.get("time_up")
    assert CoachMessage.query.filter_by(role="member").count() == 8
    # the page reopens in "goal reached" mode, the challenge card offers to continue
    html = m.get(f"/learning/challenges/{c.id}/coach").get_data(as_text=True)
    assert 'data-achieved="1"' in html
    assert f"/learning/challenges/{c.id}/coach\"" in m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    # she ends after 9 minutes: her real minutes are counted, the transcript is up to date, no second notification
    e.coach_started_at = utcnow() - timedelta(minutes=9); db.session.commit()
    m.post(f"/learning/challenges/{c.id}/coach/finish")
    e = ChallengeEntry.query.one()
    assert not e.coach_running and 530 <= e.coach_seconds <= 550 and e.practice_minutes() == 9
    assert "Extra answer number 5" in e.coach_transcript
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.challenge_entry").count() == 1


def test_clock_reaching_goal_counts_achievement(app, data):
    c = _coach_challenge(data, coach_minutes=2)
    m = _member(app)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    assert m.post(f"/learning/challenges/{c.id}/coach/goal").json["achieved"] is False   # too early
    e = ChallengeEntry.query.one()
    e.coach_started_at = utcnow() - timedelta(minutes=2, seconds=1); db.session.commit()
    d = m.post(f"/learning/challenges/{c.id}/coach/goal").json
    assert d["achieved"] is False and d["need_answer"]             # nothing said yet: one sentence first
    m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "I see a market with many people."})
    assert ChallengeEntry.query.one().coach_achieved                # that sentence reached the goal
    assert m.post(f"/learning/challenges/{c.id}/coach/goal").json["achieved"] is True


def test_walked_away_after_goal_is_counted_and_closed(app, data):
    c = _coach_challenge(data, coach_minutes=3)
    m = _member(app)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "Hello coach, I am ready."})
    e = ChallengeEntry.query.one()
    e.coach_started_at = utcnow() - timedelta(minutes=30)
    CoachMessage.query.update({CoachMessage.created_at: utcnow() - timedelta(minutes=29)})
    db.session.commit()
    m.get(f"/learning/challenges/{c.id}")
    e = ChallengeEntry.query.one()
    assert e.status == "done" and e.coach_seconds == 180 and not e.coach_running


def test_session_has_an_upper_bound(app, data):
    c = _coach_challenge(data, coach_minutes=3)
    m = _member(app)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "Hello coach, I am ready."})
    e = ChallengeEntry.query.one()
    e.coach_started_at = utcnow() - timedelta(minutes=61); db.session.commit()
    d = m.post(f"/learning/challenges/{c.id}/coach/message", json={"text": "Still here"}).json
    assert d["time_up"]
    e = ChallengeEntry.query.one()
    assert e.coach_seconds == 3600 and not e.coach_running


def test_task_picture_shown_in_challenge_and_coach(app, data):
    import io
    from PIL import Image
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    buf = io.BytesIO(); Image.new("RGB", (3000, 2000), "#c89858").save(buf, "PNG"); buf.seek(0)
    a.post("/admin/challenges", data={"skill": "vocabulary", "period": "weekly", "title_ar": "صفي الصورة",
                                      "title_en": "Describe the picture", "starts_on": date.today().isoformat(),
                                      "coach_minutes": "3", "is_published": "1", "image": (buf, "market.png")},
           content_type="multipart/form-data")
    c = Challenge.query.one()
    assert c.image_key and c.image_key.endswith(".jpg")
    m = _member(app)
    r = m.get(f"/learning/challenges/{c.id}/image")
    assert r.status_code == 200 and r.mimetype == "image/jpeg"
    img = Image.open(io.BytesIO(r.data))
    assert max(img.size) <= 1280                                     # made small for slow networks
    assert f"/learning/challenges/{c.id}/image" in m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    m.post(f"/learning/challenges/{c.id}/coach/start")
    assert f"/learning/challenges/{c.id}/image" in m.get(f"/learning/challenges/{c.id}/coach").get_data(as_text=True)
    # a bad file is refused, removing works
    a.post(f"/admin/challenges/{c.id}", data={"skill": "vocabulary", "period": "weekly", "title_ar": "صفي الصورة",
                                             "title_en": "Describe", "starts_on": date.today().isoformat(),
                                             "remove_image": "1", "is_published": "1"})
    assert Challenge.query.one().image_key is None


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
    assert p["percent"] == 100 and not p["complete"]        # the batch is still running
    from app.models import Batch
    db.session.get(Batch, data["batch"]).status = "completed"
    db.session.commit()
    p = course_progress(user, data["program"])
    assert p["complete"] and p["percent"] == 100 and p["level"] == "gold" and p["coach_minutes"] >= 1
    html = m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    assert "ach-gold" in html


def test_late_challenges_lower_the_level(app):
    from app.achievement import level_for
    assert level_for(1.0) == "gold" and level_for(0.7) == "silver" and level_for(0.2) == "bronze"
