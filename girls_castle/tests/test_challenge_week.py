"""Weekly challenge plan: 2-3 pronunciation/shadowing + 1 grammar challenge per Sunday-Saturday week,
prepared from a topic bank, then published and announced inside the platform (nothing sent outside)."""
from datetime import date, timedelta

from app.admin.challenge_week import week_start, BANK
from app.models import Challenge, DiscussionTopic, Event, Notification
from tests.conftest import login
from tests.test_voice import Fresh


def test_week_starts_on_sunday():
    assert week_start(date(2026, 12, 19)) == date(2026, 12, 13)      # Saturday -> previous Sunday
    assert week_start(date(2026, 12, 20)) == date(2026, 12, 20)      # Sunday
    assert week_start(date(2026, 12, 21)) == date(2026, 12, 20)


def test_prepare_week_adds_missing_drafts_with_trainers(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    sunday = week_start(date.today()) + timedelta(weeks=1)
    r = a.post("/admin/challenges/week", data={"week": (sunday + timedelta(days=3)).isoformat(), "voice_count": "3",
                                                "voice_trainer_id": str(data["admin"]),
                                                "grammar_trainer_id": str(data["trainer"])})
    assert r.status_code == 302
    rows = Challenge.query.all()
    assert sorted(c.skill for c in rows) == ["grammar", "pronunciation", "pronunciation", "shadowing"]
    assert all(not c.is_published and c.period == "weekly" for c in rows)
    assert all(c.starts_on == sunday and c.ends_on == sunday + timedelta(days=6) for c in rows)
    assert next(c for c in rows if c.skill == "grammar").trainer_id == data["trainer"]
    assert {c.trainer_id for c in rows if c.skill != "grammar"} == {data["admin"]}
    assert len({c.title_en for c in rows}) == 4                      # two different pronunciation topics
    a.post("/admin/challenges/week", data={"week": sunday.isoformat(), "voice_count": "3"})
    assert Challenge.query.count() == 4                              # nothing missing: not added twice
    # the next week takes new topics from the bank
    a.post("/admin/challenges/week", data={"week": (sunday + timedelta(weeks=1)).isoformat(), "voice_count": "2"})
    assert Challenge.query.count() == 7 and len({c.title_en for c in Challenge.query}) == 7
    html = a.get("/admin/challenges").get_data(as_text=True)
    assert "Weekly plan" in html or "الخطة الأسبوعية" in html


def test_publish_and_announce_week(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    sunday = week_start(date.today()) + timedelta(weeks=1)
    a.post("/admin/challenges/week", data={"week": sunday.isoformat(), "voice_count": "2",
                                            "grammar_trainer_id": str(data["trainer"])})
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    lesson = (sunday + timedelta(days=2)).isoformat() + "T19:00"
    r = a.post("/admin/challenges/week/announce", data={"week": sunday.isoformat(), "lesson_at": lesson,
                                                         "duration": "45", "tzo": "180"})
    assert r.status_code == 302
    assert all(c.is_published for c in Challenge.query)
    ev = Event.query.filter(Event.title.like("Grammar live lesson:%")).one()
    assert ev.kind == "official" and ev.event_type == "study" and ev.is_published
    assert ev.starts_at.hour == 16 and ev.created_by_id == data["trainer"]   # 19:00 Riyadh = 16:00 UTC
    topic = DiscussionTopic.query.filter_by(kind="announcement").one()
    n = Notification.query.count()
    assert n >= 2
    # announcing again does not repeat the announcement, the event or the notifications
    a.post("/admin/challenges/week/announce", data={"week": sunday.isoformat(), "lesson_at": lesson, "tzo": "180"})
    assert DiscussionTopic.query.filter_by(kind="announcement").count() == 1
    assert Event.query.filter(Event.title.like("Grammar live lesson:%")).count() == 1
    assert Notification.query.count() == n
    assert topic.title_en in m.get("/community/").get_data(as_text=True)
    # the ready-to-copy text for Telegram / WhatsApp is shown to the admin
    html = a.get("/admin/challenges").get_data(as_text=True)
    assert "تحديات الأسبوع في قلعة البنات" in html and "/learning/#challenges" in html and "بتوقيت مكة" in html


def test_members_cannot_plan_weeks(app, data):
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    r = m.post("/admin/challenges/week", data={"week": date.today().isoformat()})
    assert r.status_code in (302, 403)
    assert Challenge.query.count() == 0


def test_bank_is_complete():
    for skill, items in BANK.items():
        assert len(items) >= 6
        for i in items:
            assert i["skill"] == skill and i["title_ar"] and i["task_ar"] and i["description_ar"]
        assert len({i["title_en"] for i in items}) == len(items)
