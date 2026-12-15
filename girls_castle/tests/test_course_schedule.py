"""Automatic course release: upload once, lessons open day by day by kind, in order, and members are told."""
from datetime import date, time, timedelta, datetime

from app.extensions import db
from app.models import Program, CourseModule, Lesson, Enrollment, Notification
from app.models.base import utcnow
from app.courses.schedule import plan_release, parse_bulk
from tests.conftest import login


def test_plan_keeps_order_and_daily_quota():
    class L:
        def __init__(self, k): self.kind = k
    ls = [L("video"), L("reading"), L("task"), L("video"), L("task"), L("video")]
    start = date(2027, 1, 2)       # a Saturday
    out = plan_release(ls, start, time(8, 0), {5, 6, 0, 1, 2, 3}, {"video": 1, "reading": 1, "task": 1}, utcnow())
    days = [w.date() for _, w in out]
    assert days[:3] == [start] * 3 and days[3] == days[4] == start + timedelta(days=1)
    assert days == sorted(days) and all(w.time() == time(8, 0) for _, w in out)
    # Fridays (4) are skipped
    out = plan_release([L("video")] * 8, start, time(8, 0), {5, 6, 0, 1, 2, 3}, {"video": 1}, utcnow())
    assert all(w.weekday() != 4 for _, w in out)


def test_bulk_parse():
    rows, bad = parse_bulk("فيديو | مقدمة | Intro | https://youtu.be/x\nمهمة | سجلي | Record\nbad line\nvideo | a | b | http://x")
    assert [r["kind"] for r in rows] == ["video", "task"] and bad == [3, 4]


def test_trainer_bulk_upload_and_schedule_then_release(app, client, data):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    db.session.add(m); db.session.commit()
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()
    login(client, "admin@t.dev")
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    form = {"action": "autoschedule", "start": tomorrow, "at": "08:00", "scope": "upcoming", "module_id": m.id,
            "days": ["sat", "sun", "mon", "tue", "wed", "thu", "fri"], "per_video": 1, "per_reading": 1, "per_task": 1,
            "bulk": "فيديو | الدرس 1 | Lesson 1\nمهمة | مهمة 1 | Task 1\nفيديو | الدرس 2 | Lesson 2"}
    page = client.post(f"/admin/programs/{p.id}/content", data={**form, "step": "preview"}).get_data(as_text=True)
    assert "Lesson 2" in page or "الدرس 2" in page
    assert Lesson.query.count() == 0                     # preview saves nothing
    r = client.post(f"/admin/programs/{p.id}/content", data={**form, "step": "apply"})
    assert r.status_code == 302
    ls = Lesson.query.order_by(Lesson.position).all()
    assert len(ls) == 3 and all(not l.is_released() and not l.release_notified for l in ls)
    assert ls[0].publish_at.date() == ls[1].publish_at.date() < ls[2].publish_at.date()
    # students don't see them yet
    client.post("/auth/logout")
    from flask import g
    g.pop("_login_user", None)
    login(client, "member@t.dev")
    assert client.get(f"/courses/lesson/{ls[0].id}").status_code in (403, 404, 302)
    # time passes → the background job opens and announces day 1
    ls[0].publish_at = ls[1].publish_at = utcnow() - timedelta(minutes=1)
    db.session.commit()
    from app.telegram.reminders import announce_released_lessons
    with app.test_request_context():
        assert announce_released_lessons() == 2
        assert announce_released_lessons() == 0          # never twice
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.new_lesson").count() == 2
    g.pop("_login_user", None)
    assert client.get(f"/courses/lesson/{ls[0].id}").status_code == 200


def test_member_cannot_schedule(app, client, data):
    login(client, "member@t.dev")
    r = client.post(f"/admin/programs/{data['program']}/content", data={"action": "autoschedule", "step": "apply"})
    assert r.status_code in (302, 403)
