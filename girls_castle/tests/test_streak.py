"""Streaks: days in the castle and days of course tasks, the celebration window, winning a missed day back with points."""
from datetime import datetime, timedelta

from app.courses.tasks import local_day
from app.extensions import db
from app.models import (Batch, Celebration, CourseModule, Enrollment, Lesson, LessonProgress, MemberDay, MemberStreak,
                        PointSpend, ProgressRecord, User)
from app.models.base import utcnow
from app.streak import days_word, restore, restore_offer, state, task_day
from tests.conftest import login
from tests.test_voice import Fresh

DAY = timedelta(days=1)
NOW = datetime(2026, 12, 23, 12, 0)          # a Wednesday, 15:00 in Riyadh
TODAY = NOW.date()


def _visits(uid, *ago, base=None):
    base = base or local_day(utcnow())
    db.session.add_all([MemberDay(user_id=uid, day=base - n * DAY, kind="visit") for n in ago])
    db.session.commit()


def _points(uid, n):
    db.session.add_all([ProgressRecord(user_id=uid, kind="activity", note=f"x{i}") for i in range(n)])
    db.session.commit()


def _course(data, opened, done):
    """One task opens on each of these days (days ago) of her running batch; done: the days she finished."""
    b = db.session.get(Batch, data["batch"])
    b.start_date, b.end_date = TODAY - 20 * DAY, TODAY + 20 * DAY
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status="active"))
    m = CourseModule(program=b.program, title_en="W", title_ar="أ", position=1)
    db.session.add(m)
    for n in opened:
        at = datetime.combine(TODAY - n * DAY, datetime.min.time()) + timedelta(hours=5)      # 08:00 Riyadh
        ls = Lesson(module=m, kind="task", title_en=f"T{n}", title_ar="م", publish_at=at)
        db.session.add(ls); db.session.flush()
        if n in done:
            db.session.add(LessonProgress(user_id=data["member"], lesson_id=ls.id, status="completed",
                                          completed_at=at + timedelta(hours=4)))
    db.session.commit()
    return db.session.get(User, data["member"])


def test_days_word():
    assert [days_word(n, "ar") for n in (1, 2, 7, 11, 21, 100, 107, 365)] == [
        "يوم واحد", "يومان", "7 أيام", "11 يومًا", "21 يومًا", "100 يوم", "107 أيام", "365 يومًا"]


def test_opening_the_castle_counts_once_a_day(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _visits(data["member"], 1, 2)
    c.get("/practice/", headers={"Accept": "application/json"})        # a request an open tab sends by itself
    assert state(db.session.get(User, data["member"]))["visit"]["today"] is False
    for _ in range(2):
        page = c.get("/practice/?lang=en", headers={"Accept": "text/html"}).get_data(as_text=True)
    assert MemberDay.query.filter_by(user_id=data["member"]).count() == 3
    assert "<b>3</b>" in page[page.index("app-streak"):][:900] and "/my-castle/streak" in page


def test_missed_day_breaks_the_visit_streak(app, data):
    _visits(data["member"], 0, 1, 3, 4)
    assert state(db.session.get(User, data["member"]))["visit"]["n"] == 2


def test_task_day_belongs_to_the_day_it_opened_until_the_next_morning():
    opened = datetime(2026, 12, 21, 5)
    assert task_day(datetime(2026, 12, 21, 23), opened).day == 21      # 02:00 in Riyadh, the next day
    assert task_day(datetime(2026, 12, 22, 5, 59), opened).day == 21
    assert task_day(datetime(2026, 12, 22, 6), opened).day == 22       # after the 08:00 Sudan deadline


def test_task_streak_skips_days_without_tasks_and_waits_for_today(app, data):
    u = _course(data, opened=[0, 1, 2, 4, 5], done=[1, 2, 4, 5])       # nothing opened three days ago
    s = state(u, NOW)
    assert s["task"]["n"] == 4 and s["task"]["today"] is False and s["week"][3]["rest"] is True
    # yesterday's task can still be sent until 08:00 Sudan time: before that the day is not lost
    early = datetime(2026, 12, 24, 5)
    assert state(u, early)["task"]["n"] == 4
    late = state(u, datetime(2026, 12, 24, 7))["task"]
    assert late["n"] == 0 and late["missed"] == [TODAY] and late["before"] == 4


def test_restore_costs_points_once_and_joins_the_streaks(app, data):
    u = _course(data, opened=range(6), done=[0, 2, 3, 4, 5])
    _visits(u.id, 0, 2, 3, 4, 5, base=TODAY)                           # the same missed day in both streaks
    s = state(u, NOW)
    offer = restore_offer(u, s, NOW)
    assert offer["kinds"] == ["visit", "task"] and offer["days"] == [TODAY - DAY] and offer["cost"] == 10
    _points(u.id, 20)
    assert restore(u, NOW)[0] == "ok"
    db.session.commit()
    s = state(u, NOW)
    assert s["visit"]["n"] == s["task"]["n"] == 5                      # the day won back does not count itself
    assert [p.points for p in PointSpend.query.all()] == [10]
    assert restore(u, NOW)[0] == "none"


def test_restore_limits(app, data):
    u = db.session.get(User, data["member"])
    _visits(u.id, 0, 2, 3, base=TODAY)                                 # a two-day streak is too short
    assert restore_offer(u, state(u, NOW), NOW) is None
    _visits(u.id, 4, base=TODAY)
    assert restore_offer(u, state(u, NOW), NOW)["before"] == 3
    assert restore(u, NOW)[0] == "short" and PointSpend.query.count() == 0
    assert restore_offer(u, state(u, NOW + 3 * DAY), NOW) is None      # too late
    for n in range(10, 14):                                            # four days won back this month already
        db.session.add(MemberDay(user_id=u.id, day=TODAY - n * DAY, kind="visit_fix", created_at=NOW - 5 * DAY))
    db.session.commit()
    assert restore_offer(u, state(u, NOW), NOW) is None


def test_three_missed_days_cannot_be_won_back(app, data):
    _visits(data["member"], 0, 4, 5, 6, 7)
    u = db.session.get(User, data["member"])
    assert restore_offer(u, state(u)) is None


def test_restore_page(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _visits(data["member"], 2, 3, 4, 5)
    page = c.get("/my-castle/streak?lang=en").get_data(as_text=True)
    assert "Win your streak back" in page and "need 1" in page
    assert "enough points" in c.post("/my-castle/streak", follow_redirects=True).get_data(as_text=True)
    _points(data["member"], 15)
    assert "Win it back for 10 points" in c.get("/my-castle/streak").get_data(as_text=True)
    assert "Your streak is back: 5 days" in c.post("/my-castle/streak", follow_redirects=True).get_data(as_text=True)
    c.post("/my-castle/streak")
    assert PointSpend.query.count() == 1


def test_celebration_opens_once_in_each_streak(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _visits(data["member"], *range(1, 7))
    page = c.get("/my-castle/?lang=en").get_data(as_text=True)
    assert 'id="streak-pop"' in page and "7 days" in page
    assert 'id="streak-pop"' not in c.get("/coach/").get_data(as_text=True)          # never over an exercise
    assert 'id="streak-pop"' in c.get("/my-castle/").get_data(as_text=True)          # she has not seen it yet
    assert c.post("/my-castle/streak/seen", data={"kind": "visit"}).status_code == 204
    assert c.post("/my-castle/streak/seen", data={"kind": "x"}).status_code == 400
    assert 'id="streak-pop"' not in c.get("/my-castle/").get_data(as_text=True)
    # the streak ends: the next week in a row is celebrated again, and her longest one is kept
    MemberDay.query.filter(MemberDay.day < local_day(utcnow())).delete(); db.session.commit()
    c.get("/my-castle/")
    row = db.session.get(MemberStreak, data["member"])
    assert row.visit_cheered == 0 and row.visit_best == 7


def test_21_days_reach_the_wall_of_honour(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _visits(data["member"], *range(1, 21))
    c.get("/my-castle/")
    assert [(x.kind, x.code) for x in Celebration.query.filter_by(user_id=data["member"])] == [("days", "21")]
    assert "21 days in a row" in c.get("/my-castle/honor?lang=en").get_data(as_text=True)


def test_deleted_account_takes_its_days(app, data):
    from app.admin.member_routes import delete_account
    _visits(data["member2"], 0, 1)
    db.session.add(MemberStreak(user_id=data["member2"])); db.session.commit()
    delete_account(db.session.get(User, data["member2"])); db.session.commit()
    assert MemberDay.query.count() == 0 and MemberStreak.query.count() == 0
