"""Showing my course progress to my classmates, and hiding it (app/courses/classmates.py)."""
from datetime import timedelta

from app.courses.classmates import classmates
from app.extensions import db
from app.models import Batch, CourseModule, Enrollment, Lesson, LessonProgress, MemberProfile, Program, User
from app.models.base import utcnow
from tests.conftest import login


def _setup(data, done_by=("member", "member2")):
    p = db.session.get(Program, data["program"])
    b = db.session.get(Batch, data["batch"])
    m = CourseModule(program=p, title_en="W", title_ar="أ", position=1)
    lessons = [Lesson(module=m, title_en=f"L{i}", title_ar=f"د{i}", publish_at=utcnow() - timedelta(minutes=1)) for i in range(2)]
    db.session.add_all([m, *lessons])
    for who in ("member", "member2"):
        Enrollment.query.filter_by(user_id=data[who], batch_id=b.id).delete()
        db.session.add(Enrollment(user_id=data[who], batch_id=b.id, status="active"))
    db.session.flush()
    for who in done_by:
        db.session.add(LessonProgress(user_id=data[who], lesson_id=lessons[0].id, status="completed", completed_at=utcnow()))
    db.session.commit()
    return p, b


def _show(uid, on=True):
    MemberProfile.query.filter_by(user_id=uid).one().show_progress = on
    db.session.commit()


def _rows(data, p, viewer="member"):
    return [r["user"].id for r in classmates(db.session.get(User, data[viewer]), p)["rows"]]


def test_hidden_until_she_chooses_and_hidden_again(app, data):
    p, _b = _setup(data)
    assert _rows(data, p) == []
    _show(data["member2"])
    rows = classmates(db.session.get(User, data["member"]), p)["rows"]
    assert [(r["user"].id, r["done"], r["total"], r["me"], r["today"]) for r in rows] == [(data["member2"], 1, 2, False, False)]
    _show(data["member2"], False)
    assert _rows(data, p) == []


def test_only_the_same_batch_and_only_confirmed_seats(app, data):
    p, b = _setup(data)
    _show(data["member2"])
    seat = Enrollment.query.filter_by(user_id=data["member2"], batch_id=b.id).one()
    seat.status = "pending"
    db.session.commit()
    assert _rows(data, p) == []
    other = Batch(program=p, name="Other batch", start_date=b.start_date, end_date=b.end_date)
    seat.status, seat.batch = "active", other
    db.session.commit()
    assert _rows(data, p) == []


def test_someone_with_nothing_done_or_deactivated_is_not_listed(app, data):
    p, _b = _setup(data, done_by=("member",))
    _show(data["member"]); _show(data["member2"])
    assert _rows(data, p, "member2") == [data["member"]]
    db.session.get(User, data["member"]).is_active_account = False
    db.session.commit()
    assert _rows(data, p, "member2") == []


def test_buttons_on_the_course_page_and_profile(app, data, client):
    p, _b = _setup(data)
    u = db.session.get(User, data["member"])
    login(client, u.email)
    page = client.get(f"/courses/{p.slug}").get_data(as_text=True)
    assert 'id="classmates"' in page and 'name="show" value="1"' in page and "cm-me" not in page
    r = client.post("/my-castle/progress-visibility", data={"show": "1", "course": p.slug})
    assert r.status_code == 302 and r.location.endswith(f"/courses/{p.slug}#classmates")
    page = client.get(f"/courses/{p.slug}").get_data(as_text=True)
    assert 'name="show" value="0"' in page and "cm-me" in page
    assert 'name="show" value="0"' in client.get("/my-castle/done").get_data(as_text=True)
    assert 'name="show_progress"' in client.get("/auth/profile").get_data(as_text=True)
    assert client.post("/my-castle/progress-visibility", data={"show": "0"}).location.endswith("/my-castle/done")
    assert not MemberProfile.query.filter_by(user_id=u.id).one().show_progress
    assert client.post("/my-castle/progress-visibility", data={}).status_code == 400


def test_trainers_have_no_choice_to_make(app, data, client):
    p, _b = _setup(data)
    login(client, db.session.get(User, data["trainer"]).email)
    page = client.get(f"/courses/{p.slug}")
    assert page.status_code == 200 and "share-progress" not in page.get_data(as_text=True)
    assert client.post("/my-castle/progress-visibility", data={"show": "1"}).status_code == 400
