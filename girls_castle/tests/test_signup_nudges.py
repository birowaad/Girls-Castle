"""A new member's Telegram messages on day 1, 3, 7 and 21: who gets which, the limits, the switches."""
from datetime import datetime, timedelta

import pytest

from app import free_month as fm
from app.extensions import db
from app.models import AbsenceNudge, Event, PlacementAttempt, PracticeRoom, TaskNudge, User, VoiceSession
from app.telegram import absence, bot
from app.telegram import signup_nudges as su
from tests.test_task_nudges import student, texts, tg  # noqa: F401

DAY = datetime(2027, 1, 12)
EVENING = DAY + timedelta(hours=16)        # 18:00 in Sudan


@pytest.fixture
def new(data):
    def make(days):
        u = db.session.get(User, data["member"])
        u.preferred_language, u.created_at, u.last_seen_at = "ar", EVENING - timedelta(days=days), EVENING
        u.profile.country, u.profile.telegram_chat_id = "sudan", "777"
        db.session.commit()
        return u
    return make


def go(app, now=EVENING):
    with app.test_request_context():
        return su.run_signup_nudges(now)


def _voice(u):
    r = PracticeRoom(title="Room", host_id=u.id)
    db.session.add(r)
    db.session.flush()
    db.session.add(VoiceSession(user_id=u.id, room_id=r.id, sid="s", started_at=EVENING, last_beat=EVENING, seconds=60))
    db.session.commit()


def _event(data, title="Club", **kw):
    ev = Event(title=title, starts_at=EVENING + timedelta(days=2, hours=1), created_by_id=data["member2"], is_public=True, **kw)
    db.session.add(ev)
    db.session.commit()
    return ev


def test_day_one_level_test_once_in_the_evening(app, new, tg):
    u = new(1)
    assert go(app, EVENING - timedelta(hours=5)) == 0
    assert go(app) == 1 and go(app) == 0
    [text] = texts(tg[0])
    assert "اختبار المستوى" in text and "/streak_off" in text
    assert tg[0][0][1]["reply_markup"]["inline_keyboard"][0][0]["url"] == "https://castle.example/placement/"
    TaskNudge.query.delete()
    db.session.add(PlacementAttempt(user_id=u.id, suggested_level="A1-A2"))
    db.session.commit()
    assert go(app) == 0


def test_day_three_only_without_a_room(app, new, tg):
    u = new(3)
    assert go(app) == 1 and "اسمعي بس" in texts(tg[0])[0]
    TaskNudge.query.delete()
    _voice(u)
    assert go(app) == 0


def test_day_seven_names_an_event_open_to_her(app, new, data, tg):
    new(7)
    paid = _event(data, "Paid only", access="paid")
    paid.starts_at -= timedelta(hours=5)
    ev = _event(data, "<Club>")
    assert go(app) == 1
    [text] = texts(tg[0])
    assert "&lt;Club&gt;" in text and "14 يناير 2027" in text and "7:00 م بتوقيت السودان" in text
    assert tg[0][0][1]["reply_markup"]["inline_keyboard"][0][0]["url"].endswith(f"/events/{ev.id}")


def test_day_seven_without_an_event(app, new, tg):
    new(7)
    assert go(app) == 1 and "غرف التدرب" in texts(tg[0])[0]


@pytest.mark.parametrize("state,events,rooms,said,unsaid", [
    ("on", 1, 2, "3 فعاليات عشان", "غرف"), ("on", 1, 0, "3 فعاليات ودخول غرفتين للتدرب", "الجاي مجانًا"),
    ("on", 4, 1, "باقي ليك دخول غرفة واحدة", "باقي ليك 0"),
    ("missed", 1, 0, "لحدي نهايته", "يتجدد"), ("ahead", 0, 0, "وشهرك الجاي مجانًا", "باقي")])
def test_day_twenty_one_tells_the_truth(app, new, tg, monkeypatch, state, events, rooms, said, unsaid):
    new(21)
    monkeypatch.setattr(fm, "progress", lambda u, now: {"end": EVENING + timedelta(days=9), "events": events, "need_events": 4,
                                                        "rooms": rooms, "need_rooms": 2, "state": state, "renew": True})
    assert go(app) == 1
    [text] = texts(tg[0])
    assert said in text and unsaid not in text and "«الكورس الجاي»" in text


def test_day_twenty_one_only_for_active_free_month(app, new, tg):
    u = new(21)
    assert go(app) == 0                                              # no free month
    u.membership_status, u.membership_plan, u.membership_until = "active", "free", EVENING + timedelta(days=9)
    u.last_seen_at = EVENING - timedelta(days=8)
    db.session.commit()
    assert go(app) == 0                                              # she stopped coming
    u.last_seen_at = EVENING
    db.session.commit()
    assert go(app) == 1


def test_limits_and_switches(app, student, new, tg):  # noqa: F811
    u = new(1)
    db.session.add(TaskNudge(user_id=u.id, day=DAY.date(), kind="streak", key="up"))      # a course student: one a day
    db.session.commit()
    assert go(app) == 0
    TaskNudge.query.delete()
    db.session.add_all([TaskNudge(user_id=u.id, day=DAY.date(), kind="new", key=f"k{i}") for i in range(3)])
    db.session.commit()
    assert go(app) == 0
    TaskNudge.query.delete()
    u.profile.streak_reminders = False
    db.session.commit()
    assert go(app) == 0
    u.profile.streak_reminders = True
    db.session.commit()
    app.config["SIGNUP_NUDGES"] = False
    assert go(app) == 0
    app.config["SIGNUP_NUDGES"] = True
    assert go(app, EVENING + timedelta(days=1)) == 1                 # held back yesterday: goes out today
    assert go(app, EVENING + timedelta(days=2)) == 1 and go(app, EVENING + timedelta(days=3)) == 0   # day 3, then quiet


def test_telegram_down_is_tried_again(app, new, tg, monkeypatch):
    new(1)
    real = bot.deliver
    monkeypatch.setattr(bot, "deliver", lambda *a: bot.UNREACHED)
    assert go(app) == 0 and TaskNudge.query.count() == 0
    monkeypatch.setattr(bot, "deliver", real)
    assert go(app) == 1


def test_no_general_absence_message_in_the_first_two_weeks(app, new, data, tg, monkeypatch):
    monkeypatch.setattr(absence, "utcnow", lambda: EVENING)
    u = new(4)
    u.last_seen_at = u.created_at
    other = db.session.get(User, data["member2"])
    other.created_at = other.last_seen_at = u.created_at             # not linked: the ladder is still hers
    db.session.commit()
    with app.test_request_context():
        absence.run_absence_nudges(EVENING, force=True)
    assert {n.user_id for n in AbsenceNudge.query} == {other.id}
    u.created_at = EVENING - timedelta(days=30)
    db.session.commit()
    with app.test_request_context():
        absence.run_absence_nudges(EVENING, force=True)
    assert u.id in {n.user_id for n in AbsenceNudge.query}


def test_writing_next_course_to_the_bot(app, client, new, tg):
    u = new(21)
    head = {"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()}

    def say(text):
        client.post("/telegram/webhook", headers=head, json={"message": {"chat": {"id": 777, "type": "private"}, "text": text}})
        return texts(tg[0])[-1]
    assert "سجلناك للكورس الجاي" in say("«الكورس الجاي»")
    db.session.refresh(u.profile)
    assert u.profile.course_interest_at and tg[1][-1][0] == "courses"
    assert "وصلت رسالتك" in say("شكرا ليكم")
