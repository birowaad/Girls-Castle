"""Her weekly achievement: one point per week on her profile and dashboard instead of the list of finished tasks."""
from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import Batch, LessonProgress, User
from app.weekly import charts
from tests.conftest import login
from tests.test_course_progress import NOW, START, _setup, _task

TODAY = NOW.date()


def _finish(data, *lessons, at=NOW):
    db.session.add_all([LessonProgress(user_id=data["member"], lesson_id=ls.id, status="completed", completed_at=at)
                        for ls in lessons])
    db.session.commit()


def test_a_course_gives_one_point_for_each_of_its_six_weeks(app, data, monkeypatch):
    p, m = _setup(data, monkeypatch)
    a, b = _task(m, START, 1), _task(m, START, 1)
    c, _ = _task(m, date(2026, 12, 27), 2), _task(m, date(2026, 12, 28), 2)
    _finish(data, a, b, c)
    [chart] = charts(db.session.get(User, data["member"]), NOW, TODAY)
    assert chart["kind"] == "course" and chart["program"].id == p.id
    assert [x["value"] for x in chart["points"]] == [100, 50, None, None, None, None]
    assert chart["lines"] == ["50,0 150,50"] and chart["now"]["n"] == 2
    assert [x["below"] for x in chart["points"]] == [False, True, False, False, False, False]      # clear of the line


def test_a_week_without_tasks_breaks_the_line(app, data, monkeypatch):
    now = datetime(2027, 1, 20, 12)                                          # week 5
    p, m = _setup(data, monkeypatch, now)
    _finish(data, *[_task(m, START + timedelta(days=7 * (n - 1)), n) for n in (1, 2, 4, 5)])
    [chart] = charts(db.session.get(User, data["member"]), now, now.date())
    assert [x["value"] for x in chart["points"]] == [100, 100, None, 100, 100, None] and len(chart["lines"]) == 2


def test_after_the_course_its_chart_stays_six_weeks_then_the_calendar(app, data, monkeypatch):
    _, m = _setup(data, monkeypatch)
    _finish(data, _task(m, START, 1))
    user, end = db.session.get(User, data["member"]), db.session.get(Batch, data["batch"]).end_date
    for days, kind in ((10, "course"), (60, "calendar")):
        day = end + timedelta(days=days)
        assert [c["kind"] for c in charts(user, datetime.combine(day, NOW.time()), day)] == [kind]


def test_without_a_course_the_last_six_weeks_are_counted(app, data, monkeypatch):
    p, m = _setup(data, monkeypatch)
    for e in db.session.get(User, data["member"]).enrollments:
        db.session.delete(e)
    _finish(data, _task(m, START), _task(m, START), at=NOW - timedelta(days=7))
    _finish(data, _task(m, START))
    _finish(data, _task(m, START), at=NOW - timedelta(days=70))              # too old to show
    db.session.expire_all()
    [chart] = charts(db.session.get(User, data["member"]), NOW, TODAY)
    assert chart["kind"] == "calendar" and [x["value"] for x in chart["points"]] == [0, 0, 0, 0, 2, 1]
    assert [x["y"] for x in chart["points"]][-2:] == [100, 50]


def test_another_member_never_sees_it(app, client, data):
    db.session.get(User, data["member"]).profile.show_on_honor = True
    db.session.commit()
    login(client, "member2@t.dev")
    html = client.get(f"/my-castle/members/{data['member']}").get_data(as_text=True)
    assert "wk-plot" not in html and 'id="weekly"' not in html and "achievement-log" not in html
