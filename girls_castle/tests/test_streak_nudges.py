"""Warm streak messages on Telegram: when each goes out, the daily limit, the switches."""
from datetime import datetime, timedelta

from app.extensions import db
from app.models import MemberDay, ProgressRecord, StreakDuo, StreakNote, TaskNudge, User
from app.telegram import bot
from app.telegram import streak_nudges as sn
from tests.conftest import login
from tests.test_task_nudges import student, texts, tg  # noqa: F401

DAY = datetime(2027, 1, 12)                    # UTC; Riyadh is 3 hours ahead
NOON, NIGHT = DAY + timedelta(hours=9), DAY + timedelta(hours=18)


def member(data, *ago):
    u = db.session.get(User, data["member"])
    u.preferred_language, u.profile.telegram_chat_id = "ar", "777"
    db.session.add_all([MemberDay(user_id=u.id, day=(DAY - timedelta(days=n)).date(), kind="visit") for n in ago])
    db.session.commit()
    return u


def go(app, now):
    with app.test_request_context():
        return sn.run_streak_nudges(now)


def test_milestone_once(app, data, tg):
    member(data, *range(7))
    assert go(app, NOON) == 1 and go(app, NOON + timedelta(hours=1)) == 0
    [text] = texts(tg[0])
    assert "7 أيام" in text and "/streak_off" in text


def test_evening_reminder_only_when_needed(app, data, tg):
    member(data, *range(1, 7))
    assert go(app, NOON) == 0                                    # not in the daytime
    assert go(app, NIGHT) == 1
    [text] = texts(tg[0])
    assert "6 أيام" in text and "7 أيام" in text                 # one more day to celebrate
    db.session.add(MemberDay(user_id=data["member"], day=DAY.date(), kind="visit"))
    TaskNudge.query.delete()
    MemberDay.query.filter(MemberDay.day < DAY.date() - timedelta(days=3)).delete()
    db.session.commit()
    assert go(app, NIGHT) == 0                                   # she came today


def test_evening_reminder_at_most_three_a_week(app, data, tg):
    u = member(data, *range(1, 6))
    for n in (1, 2, 3):
        db.session.add(TaskNudge(user_id=u.id, day=(DAY - timedelta(days=n)).date(), kind="streak", key=f"x{n}:risk"))
    db.session.commit()
    assert go(app, NIGHT) == 0


def test_not_next_to_a_task_reminder_and_never_over_the_daily_cap(app, student, data, tg):  # noqa: F811
    member(data, *range(1, 6))
    db.session.add(TaskNudge(user_id=student.id, day=DAY.date(), kind="evening", key="e"))
    db.session.commit()
    assert go(app, NIGHT) == 0
    MemberDay.query.filter_by(day=(DAY - timedelta(days=5)).date()).delete()
    TaskNudge.query.delete()
    db.session.add_all([TaskNudge(user_id=student.id, day=DAY.date(), kind="new", key=f"k{i}") for i in range(3)])
    db.session.commit()
    assert go(app, NIGHT) == 0
    TaskNudge.query.delete()
    db.session.commit()
    assert go(app, NIGHT) == 1


def test_win_back_offer_only_with_enough_points(app, data, tg):
    u = member(data, *range(2, 9))
    assert go(app, NOON) == 0
    db.session.add_all([ProgressRecord(user_id=u.id, kind="activity", note=f"x{i}") for i in range(60)])
    db.session.commit()
    assert go(app, NOON) == 1
    assert "ترجعيها" in texts(tg[0])[0]
    assert tg[0][0][1]["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("/my-castle/streak#restore")


def _notes(app, data):
    a, b = db.session.get(User, data["member2"]), member(data)
    d = StreakDuo(inviter_id=a.id, friend_id=b.id, days=7, status="active", starts_on=DAY.date())
    db.session.add(d)
    db.session.flush()
    for kind, code in (("cheer", "proud"), ("dare", "words")):
        db.session.add(StreakNote(duo_id=d.id, author_id=a.id, to_id=b.id, kind=kind, code=code, day=DAY.date(), created_at=NOON))
    db.session.commit()
    return d


def test_friends_notes_come_in_one_message(app, data, tg, monkeypatch):
    _notes(app, data)
    real = bot.deliver
    monkeypatch.setattr(bot, "deliver", lambda *a: bot.UNREACHED)
    assert go(app, NOON) == 0 and TaskNudge.query.count() == 0           # Telegram is down: tried again later
    monkeypatch.setattr(bot, "deliver", real)
    assert go(app, NOON) == 1 and go(app, NOON + timedelta(minutes=10)) == 0
    [text] = texts(tg[0])
    assert "فخورة بكِ" in text and "5 كلمات" in text and all(n.told for n in StreakNote.query)


def test_nothing_after_the_friend_left_or_at_night_or_switched_off(app, data, tg):
    d = _notes(app, data)
    assert go(app, DAY + timedelta(hours=23)) == 0                        # 2 in the morning
    u = db.session.get(User, data["member"])
    with app.test_request_context():
        assert "/streak_on" in sn.set_wanted(u.profile, False)
    assert go(app, NOON) == 0
    with app.test_request_context():
        sn.set_wanted(u.profile, True)
    d.status = "left"
    db.session.commit()
    assert go(app, NOON) == 0
    d.status = "active"
    db.session.commit()
    app.config["STREAK_NUDGES"] = False
    assert go(app, NOON) == 0
    app.config["STREAK_NUDGES"] = True
    assert go(app, NOON) == 1


def test_switch_in_my_castle(app, data, tg, client):
    u = member(data)
    login(client, u.email)
    assert "إيقاف رسائل الحماس" in client.get("/my-castle/?lang=ar").get_data(as_text=True)
    client.post("/my-castle/telegram/settings", data={"action": "streak_toggle"})
    assert u.profile.streak_reminders is False and u.profile.telegram_reminders is True
