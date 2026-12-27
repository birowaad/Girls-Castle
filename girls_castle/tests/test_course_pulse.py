"""Paid students' progress shown to every member, without names or task details (app/courses/pulse.py)."""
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


def test_totals_and_one_numbered_row_for_each_student_who_started(app, data, course):
    out = course_pulse(_member(data))
    assert (out["students"], out["tasks"], out["minutes"], out["live"]) == (4, 3, 6, 1)
    rows = out["courses"][0]["rows"]
    assert [r["n"] for r in rows] == [1, 2, 3]
    assert all(set(r) == {"n", "pct", "me"} and r["pct"] % 5 == 0 and r["pct"] and not r["me"] for r in rows)


def test_older_work_is_not_counted_in_the_week(app, data, course):
    LessonProgress.query.filter_by(user_id=course["users"][0].id).one().completed_at = utcnow() - timedelta(days=8)
    db.session.commit()
    out = course_pulse(_member(data))
    assert out["tasks"] == 2 and len(out["courses"][0]["rows"]) == 3


def test_fewer_than_three_who_started_show_nothing(app, data, course):
    LessonProgress.query.filter_by(user_id=course["users"][0].id).delete()
    db.session.commit()
    assert course_pulse(_member(data)) is None


def test_team_and_unconfirmed_seats_are_not_counted(app, data, course):
    b = course["batch"]
    db.session.add_all([Enrollment(user_id=data["trainer"], batch=b, status="active"),
                        Enrollment(user_id=data["member2"], batch=b, status="pending")])
    db.session.commit()
    assert course_pulse(_member(data))["students"] == 4
    assert course_pulse(_member(data, "member2"))["state"] == "waiting"


def test_numbers_follow_a_secret_order_that_stays_the_same(app, data, course):
    ids = list(range(1, 13))

    def order(batch_id):
        return sorted(ids, key=lambda i: pulse_mod._shuffle_key(batch_id, i))
    assert order(1) == order(1) != ids
    assert order(1) != order(2)
    before = order(1)
    app.config["SECRET_KEY"] = "another secret"
    assert order(1) != before


def test_rounding():
    assert [pulse_mod._rounded(p) for p in (1, 7, 8, 52, 99, 100)] == [5, 5, 10, 50, 95, 100]


@pytest.mark.parametrize("url", ["/my-castle/", "/programs/"])
def test_a_member_sees_rows_but_no_names_or_tasks(app, data, client, course, url):
    login(client, _member(data).email)
    page = client.get(url).text
    assert 'id="course-pulse"' in page and page.count('class="cm-name pulse-name"') == 3
    assert not [w for w in NAMES + ["Secret task", "مهمة سرية", "s0@t.dev"] if w in page or w.split()[0] in page]


@pytest.mark.parametrize("url", ["/", "/programs/"])
def test_a_visitor_sees_only_the_totals(app, data, client, course, url):
    page = client.get(url).text
    assert 'id="course-pulse"' in page and "pulse-name" not in page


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
    assert me["state"] == "in" and sum(r["me"] for r in me["courses"][0]["rows"]) == 1


def test_nothing_when_the_course_is_over_or_the_tower_is_closed(app, data, course):
    from app.towers import save_open_towers
    save_open_towers([2])
    db.session.commit()
    assert course_pulse(_member(data)) is None
    save_open_towers([1])
    course["batch"].status = "completed"
    db.session.commit()
    assert course_pulse(_member(data)) is None
