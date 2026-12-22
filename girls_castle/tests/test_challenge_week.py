"""Fixed weekly schedule of Tower 2 challenges (1 grammar day with a specialist, 2 pronunciation days,
2 shadowing days): drafts generated from it, editable by the admin, published and announced inside the
platform (nothing sent outside)."""
from datetime import date, timedelta

from app.challenge_bank import BANK
from app.challenge_schedule import week_start, load_slots, ensure_upcoming, DEFAULT_SLOTS
from app.extensions import db
from app.models import Challenge, DiscussionTopic, Event, Notification
from tests.conftest import login
from tests.test_voice import Fresh


def test_week_starts_on_sunday():
    assert week_start(date(2026, 12, 19)) == date(2026, 12, 13)      # Saturday -> previous Sunday
    assert week_start(date(2026, 12, 20)) == date(2026, 12, 20)      # Sunday
    assert week_start(date(2026, 12, 21)) == date(2026, 12, 20)


def test_default_schedule_is_abeers():
    skills = sorted(s["skill"] for s in DEFAULT_SLOTS)
    assert skills == ["grammar", "pronunciation", "pronunciation", "shadowing", "shadowing"]
    assert len({s["day"] for s in DEFAULT_SLOTS}) == 5                # each on its own day


def test_auto_drafts_follow_schedule_and_are_not_repeated(app, data):
    n = ensure_upcoming()
    assert n == 10                                                    # this week + next week, 5 days each
    assert ensure_upcoming() == 0                                     # safe to run again
    rows = Challenge.query.all()
    assert all(not c.is_published and c.period == "weekly" for c in rows)
    assert len({c.title_en for c in rows}) == 10                      # different topics from the bank
    sunday = week_start(date.today())
    this_week = [c for c in rows if sunday <= c.starts_on <= sunday + timedelta(days=6)]
    assert sorted(c.skill for c in this_week).count("pronunciation") == 2
    assert all(c.ends_on == sunday + timedelta(days=6) for c in this_week)
    grammar = next(c for c in this_week if c.skill == "grammar")
    assert grammar.starts_on == sunday + timedelta(days=2) and grammar.minutes == 45
    # drafts stay hidden from students
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    assert grammar.title_en not in m.get("/learning/").get_data(as_text=True)


def test_admin_edits_schedule_with_trainers(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    form = {"day_0": "1", "skill_0": "grammar", "time_0": "19:30", "minutes_0": "60", "trainer_0": str(data["trainer"]),
            "day_1": "0", "skill_1": "pronunciation", "time_1": "21:00", "minutes_1": "30", "trainer_1": str(data["admin"]),
            "day_2": "3", "skill_2": "", "time_2": "20:00", "minutes_2": "30"}           # empty skill = removed
    r = a.post("/admin/challenges/schedule", data=form)
    assert r.status_code == 302
    slots = load_slots()
    assert [(s["day"], s["skill"], s["time"]) for s in slots] == [(0, "pronunciation", "21:00"), (1, "grammar", "19:30")]
    assert slots[1]["trainer_id"] == data["trainer"]
    # auto switched off (checkbox not sent): opening the page does not create drafts
    assert a.get("/admin/challenges").status_code == 200 and Challenge.query.count() == 0
    sunday = week_start(date.today()) + timedelta(weeks=1)
    a.post("/admin/challenges/week", data={"week": sunday.isoformat()})
    rows = Challenge.query.all()
    assert sorted(c.skill for c in rows) == ["grammar", "pronunciation"]
    assert next(c for c in rows if c.skill == "grammar").trainer_id == data["trainer"]


def test_publish_and_announce_week(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    sunday = week_start(date.today()) + timedelta(weeks=1)
    a.get("/admin/challenges")                                        # auto drafts for this + next week
    next_week = [c for c in Challenge.query if c.starts_on >= sunday]
    assert len(next_week) == 5
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    r = a.post("/admin/challenges/week/announce", data={"week": sunday.isoformat(), "sessions": "1"})
    assert r.status_code == 302
    assert all(c.is_published for c in next_week)
    assert not any(c.is_published for c in Challenge.query if c.starts_on < sunday)   # other week untouched
    evs = Event.query.filter(Event.title.like("Live %")).all()
    assert len(evs) == 5 and all(e.kind == "official" and e.event_type == "study" for e in evs)
    grammar_ev = next(e for e in evs if e.title.startswith("Live grammar"))
    assert grammar_ev.starts_at.hour == 17 and grammar_ev.duration_minutes == 45      # 20:00 Makkah = 17:00 UTC
    topic = DiscussionTopic.query.filter_by(kind="announcement").one()
    n = Notification.query.count()
    assert n >= 2
    a.post("/admin/challenges/week/announce", data={"week": sunday.isoformat(), "sessions": "1"})
    assert DiscussionTopic.query.filter_by(kind="announcement").count() == 1
    assert Event.query.filter(Event.title.like("Live %")).count() == 5
    assert Notification.query.count() == n
    assert topic.title_en in m.get(f"/community/topic/{topic.id}").get_data(as_text=True)
    html = a.get("/admin/challenges").get_data(as_text=True)
    assert "طريق التكلّم" in html and "/learning/#challenges" in html and "بتوقيت مكة" in html
    assert "متطوع" not in html
    page = m.get("/learning/").get_data(as_text=True)
    assert "ch-week-strip" in page and "متطوع" not in page


def test_members_cannot_plan_weeks(app, data):
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    r = m.post("/admin/challenges/week", data={"week": date.today().isoformat()})
    assert r.status_code in (302, 403)
    r = m.post("/admin/challenges/schedule", data={"day_0": "0", "skill_0": "grammar", "time_0": "10:00"})
    assert r.status_code in (302, 403) and Challenge.query.count() == 0


def test_bank_is_complete():
    for skill, items in BANK.items():
        assert len(items) >= 6
        for i in items:
            assert i["skill"] == skill and i["title_ar"] and i["task_ar"] and i["description_ar"]
        assert len({i["title_en"] for i in items}) == len(items)


def test_schedule_change_updates_drafts(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    a.get("/admin/challenges")                                        # 10 automatic drafts
    sunday = week_start(date.today())
    form = {"auto": "1"}
    for i, s in enumerate(DEFAULT_SLOTS[:4]):                         # drop the Thursday shadowing day
        form.update({f"day_{i}": str(s["day"]), f"skill_{i}": s["skill"], f"time_{i}": s["time"],
                     f"minutes_{i}": str(s["minutes"]), f"trainer_{i}": str(data["trainer"]) if s["skill"] == "grammar" else ""})
    a.post("/admin/challenges/schedule", data=form)
    rows = Challenge.query.all()
    assert len(rows) == 8 and not any(c.starts_on == sunday + timedelta(days=4) for c in rows)
    assert all(c.trainer_id == data["trainer"] for c in rows if c.skill == "grammar")


def test_bank_levels_are_platform_levels():
    from app.models import LEVELS
    assert all(i["level"] in LEVELS + [None] for items in BANK.values() for i in items)
