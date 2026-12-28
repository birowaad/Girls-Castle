"""Tower 1 course engine: tasks the trainer marks herself, the congratulation screen after every task, and today's
achievements (with the tower of each) on her profile and for the team."""
from datetime import date, timedelta

from app.extensions import db
from app.models import (Program, CourseModule, Lesson, LessonProgress, Enrollment, Notification, Challenge,
                        ChallengeEntry, User)
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh


def _course(data):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    talk = Lesson(module=m, kind="task", title_en="Presentation: my city", title_ar="برزنتيشن: مدينتي", position=1,
                  review_mode="teacher", publish_at=utcnow() - timedelta(minutes=5))
    clip = Lesson(module=m, kind="task", title_en="Record a clip", title_ar="سجّلي مقطعًا", position=2,
                  publish_at=utcnow() - timedelta(minutes=5))
    shadow = Lesson(module=m, kind="video", title_en="Shadowing (morning)", title_ar="شادوينق الصباح", position=3,
                    video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", publish_at=utcnow() - timedelta(minutes=5))
    db.session.add_all([m, talk, clip, shadow, Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")])
    db.session.commit()
    return p, talk, clip, shadow


def test_admin_sets_who_checks_a_task(app, client, data):
    p, talk, clip, shadow = _course(data)
    login(client, "admin@t.dev")
    page = client.get(f"/admin/programs/{p.id}/content").get_data(as_text=True)
    assert 'name="review_mode"' in page
    client.post(f"/admin/programs/{p.id}/content", data={"action": "lesson", "lesson_id": clip.id, "module_id": clip.module_id,
                                                         "kind": "task", "title_en": "Record a clip", "title_ar": "سجّلي",
                                                         "review_mode": "teacher"})
    assert db.session.get(Lesson, clip.id).review_mode == "teacher"
    client.post(f"/admin/programs/{p.id}/content", data={"action": "lesson", "lesson_id": clip.id, "module_id": clip.module_id,
                                                         "kind": "task", "title_en": "Record a clip", "title_ar": "سجّلي",
                                                         "review_mode": ""})
    assert db.session.get(Lesson, clip.id).review_mode is None


def test_auto_task_counts_on_submit_and_shows_congratulations(app, client, data):
    p, talk, clip, shadow = _course(data)
    login(client, "member@t.dev"); client.get("/lang/ar")
    r = client.post(f"/courses/lesson/{clip.id}/submit", data={"submission": "https://t.me/c/123/45 my voice note"})
    assert r.headers["Location"].endswith(f"/courses/well-done?lesson={clip.id}")
    html = client.get(r.headers["Location"]).get_data(as_text=True)
    assert "سجّلي مقطعًا" in html and "البرج 1" in html
    assert "برزنتيشن: مدينتي" in html                              # next task
    prog = LessonProgress.query.filter_by(lesson_id=clip.id).one()
    assert prog.status == "completed" and not prog.awaiting_grade
    # a second sending (an edit) does not show the screen again
    r = client.post(f"/courses/lesson/{clip.id}/submit", data={"submission": "new link"})
    assert r.headers["Location"].endswith(f"/courses/lesson/{clip.id}")


def test_video_lesson_offers_the_screen_without_cutting_the_video(app, client, data):
    p, talk, clip, shadow = _course(data)
    login(client, "member@t.dev")
    d = client.post(f"/courses/lesson/{shadow.id}/progress", json={"status": "completed", "seconds": 300}).json
    assert d["status"] == "completed" and d["done_url"] == f"/courses/well-done?lesson={shadow.id}"
    assert client.get(d["done_url"]).status_code == 200


def test_well_done_only_for_finished_work(app, client, data):
    p, talk, clip, shadow = _course(data)
    login(client, "member@t.dev")
    assert client.get(f"/courses/well-done?lesson={clip.id}").headers["Location"].endswith(f"/courses/lesson/{clip.id}")


def test_teacher_marks_presentation(app, data):
    p, talk, clip, shadow = _course(data)
    m = Fresh(app.test_client()); login(m, "member@t.dev"); m.get("/lang/ar")
    r = m.post(f"/courses/lesson/{talk.id}/submit", data={"submission": "My presentation: https://drive.google.com/file/d/abc"})
    html = m.get(r.headers["Location"]).get_data(as_text=True)
    assert "ستستمع لها" in html or "will listen" in html
    prog = LessonProgress.query.filter_by(lesson_id=talk.id).one()
    assert prog.status == "completed" and prog.awaiting_grade
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.task_to_grade").count() == 1
    tr = Fresh(app.test_client()); login(tr, "trainer@t.dev")
    rb = tr.get(f"/admin/programs/{p.id}/daily")
    board = rb.get_data(as_text=True)
    assert rb.status_code == 200, rb.status_code
    assert f"/admin/programs/{p.id}/grading" in board
    page = tr.get(f"/admin/programs/{p.id}/grading").get_data(as_text=True)
    assert "Sara Member" in page and 'href="https://drive.google.com/file/d/abc"' in page
    assert tr.post(f"/admin/programs/{p.id}/grading", data={"progress_id": prog.id, "score": "150"}).status_code == 302
    assert db.session.get(LessonProgress, prog.id).teacher_score is None
    tr.post(f"/admin/programs/{p.id}/grading", data={"progress_id": prog.id, "score": "85", "feedback": "Great flow!"})
    prog = db.session.get(LessonProgress, prog.id)
    assert prog.teacher_score == 85 and prog.teacher_feedback == "Great flow!" and prog.graded_by_id == data["trainer"]
    assert not prog.awaiting_grade
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.task_graded").count() == 1
    lesson = m.get(f"/courses/lesson/{talk.id}").get_data(as_text=True)
    assert "85/100" in lesson and "Great flow!" in lesson
    from app.courses.tasks import achievement
    assert achievement(data["member"], p)["teacher_avg"] == 85
    # another course's trainer cannot mark here
    other = Fresh(app.test_client()); login(other, "trainer2@t.dev")
    assert other.get(f"/admin/programs/{p.id}/grading").status_code == 403


def test_today_achievements_with_towers(app, data):
    from app.achievement import today_done
    p, talk, clip, shadow = _course(data)
    free = Challenge(skill="grammar", period="weekly", title_en="Free one", title_ar="تحدي مجاني", starts_on=date.today(),
                     ends_on=date.today() + timedelta(days=6), is_published=True)
    paid = Challenge(skill="vocabulary", period="weekly", title_en="Course one", title_ar="تحدي الكورس", starts_on=date.today(),
                     ends_on=date.today() + timedelta(days=6), is_published=True, program_id=p.id)
    db.session.add_all([free, paid]); db.session.commit()
    m = Fresh(app.test_client()); login(m, "member@t.dev"); m.get("/lang/ar")
    m.post(f"/courses/lesson/{clip.id}/submit", data={"submission": "done"})
    r = m.post(f"/learning/challenges/{free.id}/submit", data={"answer": "my answer"})
    assert r.headers["Location"].endswith(f"/courses/well-done?challenge={free.id}")
    assert "البرج 2" in m.get(r.headers["Location"]).get_data(as_text=True)
    m.post(f"/learning/challenges/{paid.id}/submit", data={"answer": "my answer"})
    user = db.session.get(User, data["member"])
    done = today_done(user)
    towers = {(d["kind"], d["tower"]) for d in done}
    assert ("task", 1) in towers and ("challenge", 2) in towers and ("challenge", 1) in towers
    # yesterday's work is not today's
    LessonProgress.query.update({LessonProgress.completed_at: utcnow() - timedelta(days=2)}); db.session.commit()
    assert not any(d["kind"] == "task" for d in today_done(user))
    # the admin's member page shows the list; her profile shows only the weekly chart, and another member neither
    html = m.get(f"/my-castle/members/{data['member']}").get_data(as_text=True)
    assert 'id="weekly"' in html and "إنجازات اليوم" not in html and "تحدي الكورس" not in html
    a = Fresh(app.test_client()); login(a, "admin@t.dev"); a.get("/lang/ar")
    assert "تحدي الكورس" in a.get(f"/admin/members/{data['member']}").get_data(as_text=True)
    o = Fresh(app.test_client()); login(o, "member2@t.dev")
    html = o.get(f"/my-castle/members/{data['member']}").get_data(as_text=True)
    assert "weekly-h" not in html and "achievement-log" not in html
