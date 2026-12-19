"""Castle points: a placement retake before the month is up costs points (never money); lessons, course tasks and
challenges add points; the admin sets the values; the test is offered in Towers 1 and 2."""
from datetime import date, timedelta

from app.extensions import db
from app.models import (PlacementAttempt, ProgressRecord, PointSpend, SiteSetting, User, Program, CourseModule, Lesson,
                        Challenge)
from app.models.base import utcnow
from app.journey import contribution, points, rank_for
from app.points import balance
from tests.conftest import login
from tests.test_voice import Fresh


def _attempt(uid, days_ago):
    a = PlacementAttempt(user_id=uid, suggested_level="A2", total=40, created_at=utcnow() - timedelta(days=days_ago))
    db.session.add(a); db.session.commit()
    return a


def _earn(uid, n):
    for i in range(n):
        db.session.add(ProgressRecord(user_id=uid, kind="activity", note=f"x{i}"))
    db.session.commit()


def _member(app):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    return c


def test_first_test_free_and_free_after_a_month(app, data):
    c = _member(app)
    page = c.get("/placement/?lang=en").get_data(as_text=True)
    assert "data-start disabled" not in page and "Retake now with points" not in page
    _attempt(data["member"], 31)
    page = c.get("/placement/?lang=en").get_data(as_text=True)
    assert "data-start disabled" not in page and "Retake now with points" not in page
    assert PointSpend.query.count() == 0


def test_early_retake_blocked_without_enough_points(app, data):
    c = _member(app)
    _attempt(data["member"], 5)
    _earn(data["member"], 4)
    page = c.get("/placement/?lang=en").get_data(as_text=True)
    assert "Retake now with points" in page and "Not enough points yet" in page and "data-start disabled" in page
    r = c.post("/placement/unlock", follow_redirects=True)
    assert "enough points" in r.get_data(as_text=True)
    assert PointSpend.query.count() == 0
    assert c.post("/placement/submit", data={"answers": "[]", "tasks": "[]"}).status_code == 429


def test_early_retake_with_points(app, data):
    c = _member(app)
    _attempt(data["member"], 5)
    _earn(data["member"], 25)
    user = db.session.get(User, data["member"])
    before = balance(user)
    rank_before = rank_for(contribution(user))["points"]
    page = c.get("/placement/?lang=en").get_data(as_text=True)
    assert "Retake now for 20 points" in page
    r = c.post("/placement/unlock", follow_redirects=True).get_data(as_text=True)
    assert "20 points taken" in r and "data-start disabled" not in r and "You paid the retake points" in r
    assert balance(user)["balance"] == before["balance"] - 20
    assert rank_for(contribution(user))["points"] == rank_before       # titles use earned points: unchanged
    c.post("/placement/unlock")                                         # paying twice does nothing
    assert PointSpend.query.count() == 1
    assert c.post("/placement/submit", data={"answers": "[]", "tasks": "[]"}).status_code == 200
    # after this new test she waits (or pays) again
    assert c.post("/placement/submit", data={"answers": "[]", "tasks": "[]"}).status_code == 429


def test_admin_sets_cost_and_point_values(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    assert "Castle points" in a.get("/admin/points?lang=en").get_data(as_text=True)
    a.post("/admin/points", data={"placement_retake_points": "5", "points_lesson": "4", "points_task": "6",
                                  "points_challenge": "7"})
    assert db.session.get(SiteSetting, "placement_retake_points").value == "5"
    c = _member(app)
    _attempt(data["member"], 5)
    _earn(data["member"], 6)
    assert "Retake now for 5 points" in c.get("/placement/?lang=en").get_data(as_text=True)
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    assert m.get("/admin/points").status_code in (302, 403)


def _course(data):
    p = Program.query.first()
    mod = CourseModule(program_id=p.id, title_en="M", title_ar="M", position=0)
    db.session.add(mod); db.session.flush()
    video = Lesson(module_id=mod.id, kind="video", title_en="V", title_ar="V", position=0)
    task = Lesson(module_id=mod.id, kind="task", title_en="T", title_ar="T", position=1)
    db.session.add_all([video, task]); db.session.commit()
    return p, video, task


def test_lessons_tasks_challenges_add_points_once(app, data):
    user = db.session.get(User, data["member"])
    base = points(contribution(user))
    p, video, task = _course(data)
    c = _member(app)
    from app.courses import routes as cr
    cr_can = cr.can_view_course
    cr.can_view_course = lambda program: True
    try:
        r = c.post(f"/courses/lesson/{video.id}/progress", json={"status": "completed"})
        assert r.get_json()["points"] == 2
        assert points(contribution(user)) == base + 2                  # lesson value, not lesson + activity
        c.post(f"/courses/lesson/{video.id}/progress", json={"status": "completed"})
        assert points(contribution(user)) == base + 2                  # only once
        r = c.post(f"/courses/lesson/{task.id}/submit", data={"submission": "my answer"}, follow_redirects=True)
        assert "+3 castle points" in r.get_data(as_text=True)
        assert points(contribution(user)) == base + 5
    finally:
        cr.can_view_course = cr_can
    ch = Challenge(skill="grammar", period="weekly", title_en="G", title_ar="G", task_en="do", task_ar="do",
                   starts_on=date.today(), ends_on=date.today() + timedelta(days=6), is_published=True)
    db.session.add(ch); db.session.commit()
    r = c.post(f"/learning/challenges/{ch.id}/submit", data={"answer": "done it"}, follow_redirects=True)
    assert "+3 castle points" in r.get_data(as_text=True)
    assert points(contribution(user)) == base + 5 + 3 + 3              # +3 challenge, +3 for its 30 practice minutes


def test_placement_offered_in_towers_1_and_2(app, data):
    c = _member(app)
    for url in ("/tower/1/?lang=en", "/learning/?lang=en"):
        html = c.get(url).get_data(as_text=True)
        assert "Your first placement test is free" in html and "Your points:" in html
    _attempt(data["member"], 5)
    html = c.get("/tower/1/?lang=en").get_data(as_text=True)
    assert "Free retake from" in html and "Or now for 20 points" in html
    assert "tp-placement" not in c.get("/tower/3/?lang=en").get_data(as_text=True)          # only Towers 1 and 2
