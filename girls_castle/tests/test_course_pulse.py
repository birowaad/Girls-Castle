"""Paid students' progress shown to every member, as general percentages, without names, details or how many they are (app/courses/pulse.py)."""
from datetime import timedelta

import pytest

from app.courses import pulse as pulse_mod
from app.courses.pulse import course_pulse
from app.extensions import db
from app.models import Batch, CourseModule, Enrollment, Lesson, LessonProgress, Program, User
from app.models.base import utcnow
from tests.conftest import login, make

NAMES = ["Zahra Hidden", "Yusra Hidden", "Widad Hidden", "Thuraya Hidden"]


@pytest.fixture
def course(app, data):
    """Four students in the running batch, three of whom have finished the first of two tasks."""
    p, b = db.session.get(Program, data["program"]), db.session.get(Batch, data["batch"])
    m = CourseModule(program=p, title_en="W", title_ar="أ", position=1)
    lessons = [Lesson(module=m, kind="task", title_en=f"Secret task {i}", title_ar=f"مهمة سرية {i}",
                      publish_at=utcnow() - timedelta(hours=1)) for i in range(2)]
    users = [make(f"s{i}@t.dev", "member", n) for i, n in enumerate(NAMES)]
    db.session.add_all([m, *lessons, *(Enrollment(user=u, batch=b, status="active") for u in users)])
    db.session.flush()
    db.session.add_all(LessonProgress(user_id=u.id, lesson_id=lessons[0].id, status="completed", completed_at=utcnow(),
                                      audio_seconds=120) for u in users[:3])
    db.session.commit()
    return {"program": p, "batch": b, "users": users, "lessons": lessons}


def _member(data, who="member"):
    return db.session.get(User, data[who])


def test_percentages_of_all_the_students_together(app, data, course):
    row = course_pulse(_member(data))["courses"][0]
    # 3 of 4 students finished 1 of 2 tasks
    assert (row["tasks"], row["active"]) == (40, 75) and row["course"] % 5 == 0 and row["course"]
    assert set(row) == {"id", "name_ar", "name_en", "batch", "week", "course", "tasks", "active"}    # id = the batch; nothing that counts students


def test_older_work_does_not_make_a_student_active(app, data, course):
    LessonProgress.query.filter_by(user_id=course["users"][0].id).one().completed_at = utcnow() - timedelta(days=8)
    db.session.commit()
    assert course_pulse(_member(data))["courses"][0]["active"] == 50


def test_fewer_than_three_who_started_show_nothing(app, data, course):
    LessonProgress.query.filter_by(user_id=course["users"][0].id).delete()
    db.session.commit()
    assert course_pulse(_member(data)) is None


def test_team_and_unconfirmed_seats_are_not_counted(app, data, course):
    b = course["batch"]
    db.session.add_all([Enrollment(user_id=data["trainer"], batch=b, status="active"),
                        Enrollment(user_id=data["member2"], batch=b, status="pending")])
    db.session.commit()
    assert course_pulse(_member(data))["courses"][0]["active"] == 75
    assert course_pulse(_member(data, "member2"))["state"] == "waiting"


def test_rounding():
    assert [pulse_mod._rounded(p) for p in (0, 1, 7, 8, 52, 99, 100)] == [0, 5, 5, 10, 50, 95, 100]


@pytest.mark.parametrize("url, member", [("/my-castle/", True), ("/programs/", True), ("/", False), ("/programs/", False)])
def test_the_page_shows_percentages_only(app, data, client, course, url, member):
    if member:
        login(client, _member(data).email)
    page = client.get(url).text
    card = page[page.index('id="course-pulse"'):]
    card = card[:card.index("</section>")]
    assert "75%" in card and "مشتركة" not in card and "Student" not in card
    assert not [w for w in NAMES + ["Secret task", "مهمة سرية", "s0@t.dev"] if w in page or w.split()[0] in page]


def test_invitation_goes_to_the_open_batch_and_a_student_is_told_she_is_in(app, data, client, course):
    p = course["program"]
    db.session.add(Batch(program=p, name="Batch 2", start_date=course["batch"].end_date, discount_percent=20,
                         end_date=course["batch"].end_date + timedelta(days=40), capacity=5, status="open"))
    db.session.get(Batch, data["batch2"]).status = "cancelled"
    db.session.commit()
    out = course_pulse(_member(data))
    assert out["state"] == "out" and out["next"].name == "Batch 2"
    login(client, _member(data).email)
    assert f'href="/programs/{p.slug}"' in client.get("/my-castle/").text
    me = course_pulse(course["users"][0])
    assert me["state"] == "in"


def test_nothing_when_the_course_is_over_or_the_tower_is_closed(app, data, course):
    from app.towers import save_open_towers
    save_open_towers([2])
    db.session.commit()
    assert course_pulse(_member(data)) is None
    save_open_towers([1])
    course["batch"].status = "completed"
    db.session.commit()
    assert course_pulse(_member(data)) is None
