"""A confirmed seat keeps her own paid course open after the free month (or a membership) ends. Nothing else opens."""
from datetime import date, timedelta

import pytest

from app.extensions import db
from app.models import Challenge, CourseModule, Enrollment, Lesson, Program, User
from app.models.base import utcnow
from tests.conftest import login
from tests.test_partners import SAT, _plan, _setup


def _expire(*ids):
    for uid in ids:
        u = db.session.get(User, uid)
        u.membership_status, u.membership_plan = "active", "free"
        u.membership_until = utcnow() - timedelta(days=1)
        u.founding_until = None
    db.session.commit()
    assert all(db.session.get(User, uid).access()[0] == "guest" for uid in ids)


def _to_membership(r):
    return r.status_code == 302 and r.headers["Location"].endswith("/membership")


@pytest.fixture
def course(app, client, data):
    p, b, m3 = _setup(app, data)
    calls, live = _plan(client, p, b, live_url="https://meet.example/x")
    _expire(data["member"], data["member2"], m3)
    return {"p": p, "call": calls[SAT], "live": live}


def test_her_paid_course_stays_open(client, course, data):
    login(client, "member@t.dev")
    lesson = f"/courses/lesson/{course['call'].id}"
    assert client.get("/courses/speaking-course").status_code == 200
    assert client.get("/courses/mine").status_code == 200
    assert client.get(lesson).status_code == 200
    r = client.get(f"/courses/live/{course['live'].id}")
    assert r.headers["Location"] == "https://meet.example/x"
    r = client.get(f"{lesson}/partner-room")                     # and the call room itself opens
    assert "/practice/room/" in r.headers["Location"]
    assert client.get(r.headers["Location"]).status_code == 200
    r = client.post(f"{lesson}/partner-done")
    assert "/courses/well-done" in r.headers["Location"]
    assert client.get(r.headers["Location"]).status_code == 200


def test_her_courses_challenge_stays_open(client, course, data):
    today = date.today()
    mine, free = (Challenge(title_en=n, title_ar=n, skill="speaking", period="weekly", starts_on=today, ends_on=today + timedelta(days=5),
                            is_published=True, program_id=pid) for n, pid in (("Course", course["p"].id), ("Free", None)))
    db.session.add_all([mine, free]); db.session.commit()
    login(client, "member@t.dev")
    assert client.get(f"/learning/challenges/{mine.id}").status_code == 200
    assert _to_membership(client.get(f"/learning/challenges/{free.id}"))


def test_nothing_else_opens(client, course, data):
    free = Program(slug="phonetics", name_en="Phonetics", name_ar="صوتيات", levels="B1-B2", tower=2, is_published=True)
    free_lesson = Lesson(title_en="Sounds", title_ar="أصوات", kind="text")
    free.modules = [CourseModule(title_en="M", title_ar="م", lessons=[free_lesson])]
    db.session.add(free); db.session.commit()
    login(client, "member@t.dev")
    for url in ("/courses/phonetics", f"/courses/lesson/{free_lesson.id}", "/courses/debate-club", "/practice/",
                "/courses/no-such-course", "/learning/"):
        assert _to_membership(client.get(url)), url


@pytest.mark.parametrize("status", ["pending", "withdrawn"])
def test_an_unpaid_seat_opens_nothing(client, course, data, status):
    Enrollment.query.filter_by(user_id=data["member"]).update({"status": status}); db.session.commit()
    login(client, "member@t.dev")
    for url in ("/courses/speaking-course", "/courses/mine", f"/courses/lesson/{course['call'].id}"):
        assert _to_membership(client.get(url)), url
