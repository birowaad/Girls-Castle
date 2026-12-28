"""Course tasks the platform checks by itself, today's tasks and her achievement level in a course."""
from datetime import timedelta

from app.extensions import db
from app.models import Program, CourseModule, Lesson, LessonProgress, Enrollment
from app.models.base import utcnow
from app.courses.tasks import parse_quiz, grade, normalize, todays_tasks, achievement
from tests.conftest import login

QUIZ = "She ___ to school every day. | goes\nI'm ___ tired. | so / very\nHe ___ a doctor. | *is | are | am"


def test_parse_and_grade():
    qs, bad = parse_quiz(QUIZ + "\nno answer here\nTwo stars | *a | *b")
    assert [q["kind"] for q in qs] == ["blank", "blank", "choice"] and bad == [4, 5]
    assert qs[1]["answers"] == ["so", "very"] and qs[2]["options"] == ["is", "are", "am"]
    assert normalize("  Goes. ") == "goes" and normalize("I\u2019m") == "i'm"
    r = grade(qs, {0: "GOES", 1: "very!", 2: "are"})
    assert r["right"] == 2 and r["total"] == 3 and r["score"] == 67 and r["marks"] == [True, True, False]


def _course(data, quiz=QUIZ, kind="task"):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    ls = Lesson(module=m, kind=kind, title_en="Grammar check", title_ar="تدريب القواعد", position=1, quiz=quiz,
                publish_at=utcnow() - timedelta(minutes=5))
    later = Lesson(module=m, kind="video", title_en="Tomorrow", title_ar="غدًا", position=2,
                   publish_at=utcnow() + timedelta(days=1))
    db.session.add_all([m, ls, later, Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")])
    db.session.commit()
    return p, ls


def test_member_answers_and_platform_marks(app, client, data):
    p, ls = _course(data)
    login(client, "member@t.dev")
    page = client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    assert "She ___ to school every day." in page and 'name="q2"' in page
    # "mark as done" cannot skip the questions
    client.post(f"/courses/lesson/{ls.id}/progress", json={"status": "completed"})
    assert LessonProgress.query.filter_by(user_id=data["member"], lesson_id=ls.id, status="completed").count() == 0
    # a written answer alone is not enough either
    client.post(f"/courses/lesson/{ls.id}/submit", data={"submission": "my work"})
    assert LessonProgress.query.filter_by(user_id=data["member"], lesson_id=ls.id).first().status == "started"
    # 1 of 3: below the pass mark
    client.post(f"/courses/lesson/{ls.id}/quiz", data={"q0": "go", "q1": "so", "q2": "am"})
    prog = LessonProgress.query.filter_by(user_id=data["member"], lesson_id=ls.id).first()
    assert prog.score == 33 and prog.attempts == 1 and prog.status == "started"
    page = client.get(f"/courses/lesson/{ls.id}?checked=1").get_data(as_text=True)
    assert "✗" in page and "Correct answer" not in page and "الإجابة الصحيحة" not in page
    # all right: done, best score kept
    client.post(f"/courses/lesson/{ls.id}/quiz", data={"q0": "Goes", "q1": "very", "q2": "is"})
    db.session.refresh(prog)
    assert prog.score == 100 and prog.attempts == 2 and prog.status == "completed" and prog.completed_at
    client.post(f"/courses/lesson/{ls.id}/quiz", data={"q0": "x"})
    db.session.refresh(prog)
    assert prog.score == 100 and prog.status == "completed"
    a = achievement(data["member"], p)
    assert a["pct"] == 100 and a["avg_score"] == 100 and a["level"] == "done"


def test_course_page_shows_today_and_level(app, client, data):
    p, ls = _course(data)
    login(client, "member@t.dev")
    page = client.get(f"/courses/{p.slug}").get_data(as_text=True)
    assert 'id="today"' in page and 'id="achievement"' in page
    assert "Grammar check" in page or "تدريب القواعد" in page
    status = {}
    now = ls.publish_at      # "today" is the day the lesson opened: right after midnight, 5 minutes ago was yesterday
    res = todays_tasks([ls], status, now)
    assert res["today"] == [ls] and res["done_today"] == 0
    old = Lesson(module=ls.module, kind="reading", title_en="Old", title_ar="قديم", position=3,
                 publish_at=utcnow() - timedelta(days=3))
    res = todays_tasks([old, ls], {}, now)
    assert res["late"] == [old] and res["late_n"] == 1


def test_trainer_adds_questions_in_lesson_form(app, client, data):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    db.session.add(m); db.session.commit()
    login(client, "trainer@t.dev")
    base = {"action": "lesson", "module_id": m.id, "kind": "task", "title_en": "T", "title_ar": "ت"}
    r = client.post(f"/admin/programs/{p.id}/content", data={**base, "quiz": "bad line"}, follow_redirects=True)
    assert Lesson.query.count() == 0
    client.post(f"/admin/programs/{p.id}/content", data={**base, "quiz": QUIZ, "pass_pct": "80"})
    ls = Lesson.query.one()
    assert ls.quiz == QUIZ and ls.pass_pct == 80
    page = client.get(f"/admin/programs/{p.id}/content?edit={ls.id}").get_data(as_text=True)
    assert "She ___ to school" in page


def test_video_lesson_with_questions_is_done_only_by_passing(app, client, data):
    p, ls = _course(data, quiz="Pick one | *yes | no", kind="video")
    login(client, "member@t.dev")
    client.post(f"/courses/lesson/{ls.id}/progress", json={"status": "completed"})
    assert LessonProgress.query.filter_by(user_id=data["member"], lesson_id=ls.id).one().status == "started"
    page = client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    assert 'value="completed"' not in page          # no "mark as done" button
    client.post(f"/courses/lesson/{ls.id}/quiz", data={"q0": "yes"})
    assert LessonProgress.query.filter_by(user_id=data["member"], lesson_id=ls.id).one().status == "completed"
