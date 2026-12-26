"""The course page's two indicators: today's tasks by day, and the whole course by weeks."""
from datetime import date, datetime, timedelta

import app.models.practice as practice
from app.courses import progress
from app.extensions import db
from app.models import Batch, CourseModule, Enrollment, Lesson, LessonProgress, Program
from app.models.base import utcnow
from tests.conftest import login

START = date(2026, 12, 19)                      # a Saturday
NOW = datetime(2026, 12, 29, 12)                # Tuesday of week 2


def _setup(data, monkeypatch, now=NOW):
    monkeypatch.setattr(practice, "utcnow", lambda: now)
    p, b = db.session.get(Program, data["program"]), db.session.get(Batch, data["batch"])
    b.start_date, b.end_date = START, START + timedelta(days=41)
    m = CourseModule(program=p, title_en="W", title_ar="أ", position=1)
    db.session.add_all([m, Enrollment(user_id=data["member"], batch_id=b.id, status="active")])
    db.session.commit()
    return p, m


def _task(m, day, week=None, held=False):
    from app.telegram_import import HOLD_DATE
    ls = Lesson(module=m, kind="task", title_en="T", title_ar="م", week_no=week,
                publish_at=HOLD_DATE if held else day and datetime.combine(day, datetime.min.time()) + timedelta(hours=5))
    db.session.add(ls); db.session.commit()
    return ls


def _done(*lessons):
    return {ls.id: "completed" for ls in lessons}


def test_daily_follows_today_then_the_week(app, data, monkeypatch):
    p, m = _setup(data, monkeypatch)
    assert progress.daily(p, {}, NOW) is None
    sun, mon = _task(m, date(2026, 12, 27), 2), _task(m, date(2026, 12, 28), 2)
    t1, t2 = _task(m, date(2026, 12, 29), 2), _task(m, date(2026, 12, 29), 2)
    _task(m, date(2026, 12, 30), 2)             # tomorrow: not counted yet
    d = progress.daily(p, _done(sun, t1), NOW)
    assert d["of"] == "today" and d["pct"] == 50 and d["level"] == "middle"
    assert d["week"] == {"done": 2, "total": 4, "pct": 50}
    assert [x["state"] for x in d["days"]] == ["empty", "full", "none", "part", "ahead", "ahead", "ahead"]
    assert [x["is_today"] for x in d["days"]].index(True) == 3
    assert progress.daily(p, _done(t1, t2), NOW)["level"] == "done"
    friday = datetime(2027, 1, 1, 12)            # nothing opens on Friday: the week so far
    monkeypatch.setattr(practice, "utcnow", lambda: friday)
    d = progress.daily(p, _done(sun, mon), friday)
    assert d["of"] == "week" and d["pct"] == 40


def test_overall_gives_each_of_the_six_weeks_an_equal_share(app, data, monkeypatch):
    p, m = _setup(data, monkeypatch)
    a, b = _task(m, START, 1), _task(m, START, 1)
    c, later = _task(m, date(2026, 12, 27), 2), _task(m, date(2026, 12, 31), 2)
    w = progress.overall(data["member"], p, {}, NOW)
    assert w["pct"] == 0 and w["level"] == "new" and len(w["weeks"]) == 6 and w["current"] == 2
    assert [x["state"] for x in w["weeks"]] == ["past", "current"] + ["ahead"] * 4
    w = progress.overall(data["member"], p, _done(a, b, c), NOW)
    assert w["weeks"][0]["pct"] == 100 and w["weeks"][1]["pct"] == 50      # Thursday's task already counts
    assert w["pct"] == 25 and (w["done"], w["total"]) == (3, 3)            # (1 + 0.5) / 6
    # filling a later week does not lower the number
    _task(m, None, 3, held=True)
    assert progress.overall(data["member"], p, _done(a, b, c), NOW)["pct"] == 25


def test_overall_reaches_100_only_at_the_end(app, data, monkeypatch):
    p, m = _setup(data, monkeypatch)
    tasks = [_task(m, START + timedelta(days=7 * (n - 1)), n) for n in (1, 2, 3, 4, 6)]    # week 5 stays empty
    intro = _task(m, None)                       # no date: week 1
    assert progress.overall(data["member"], p, _done(intro, *tasks[:2]), NOW)["pct"] == 33
    after = datetime(2027, 2, 1, 12)
    monkeypatch.setattr(practice, "utcnow", lambda: after)
    w = progress.overall(data["member"], p, _done(intro, *tasks), after)
    assert w["pct"] == 100 and w["level"] == "done" and w["current"] is None
    assert progress.overall(data["member"], p, _done(*tasks), after)["pct"] == 90


def test_lessons_outside_the_plan_join_the_week_they_opened_in(app, data, monkeypatch):
    p, m = _setup(data, monkeypatch)
    _task(m, date(2026, 12, 10)); _task(m, date(2026, 12, 28)); _task(m, None, held=True)
    assert [x["total"] for x in progress.overall(data["member"], p, {}, NOW)["weeks"]] == [1, 1, 0, 0, 0, 0]


def test_free_course_has_no_weeks(app, data, monkeypatch):
    p, m = _setup(data, monkeypatch)
    p.tower = 2
    a, _ = _task(m, None), _task(m, None)
    w = progress.overall(data["member"], p, _done(a), NOW)
    assert w["weeks"] == [] and w["pct"] == 50 and progress.daily(p, {}, NOW) is None


def test_course_page_and_congratulation_screen_agree(app, client, data):
    p, b = db.session.get(Program, data["program"]), db.session.get(Batch, data["batch"])
    m = CourseModule(program=p, title_en="W", title_ar="أ", position=1)
    db.session.add_all([m, Enrollment(user_id=data["member"], batch_id=b.id, status="active")])
    ls = Lesson(module=m, kind="reading", title_en="T", title_ar="م", publish_at=utcnow())
    db.session.add(ls); db.session.commit()
    login(client, "member@t.dev"); client.get("/lang/ar")
    page = client.get(f"/courses/{p.slug}").get_data(as_text=True)
    assert "مستوى إنجاز المهام اليومية" in page and "مستوى إنجازك في الكورس" not in page
    assert "إنجازك العام في الكورس" in page and page.count('class="cp-ahead"') >= 5 and "الأسبوع 1 من 6" in page
    db.session.add(LessonProgress(user_id=data["member"], lesson_id=ls.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    assert "أنجزتِ 16% من الكورس" in client.get(f"/courses/{p.slug}").get_data(as_text=True)
    assert "16%" in client.get(f"/courses/well-done?lesson={ls.id}").get_data(as_text=True)
