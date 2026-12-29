"""Abeer's messages around the level test: the words of her plan, each once, to whom and when."""
import json
from datetime import datetime, timedelta

import pytest

from app.extensions import db
from app.models import PlacementAttempt, TaskNudge, User
from app.models.base import utcnow
from app.telegram import bot
from app.telegram import level_plan as lp
from tests.conftest import login
from tests.test_task_nudges import texts, tg  # noqa: F401

NOW = datetime(2027, 1, 12, 16)      # 18:00 in Sudan
NIGHT = datetime(2027, 1, 12, 1)     # 03:00 in Sudan


@pytest.fixture
def her(data):
    u = db.session.get(User, data["member"])
    u.preferred_language, u.last_seen_at = "ar", NOW - timedelta(days=2)
    u.created_at = NOW - timedelta(days=60)
    u.profile.country, u.profile.telegram_chat_id = "sudan", "777"
    db.session.commit()
    return u


def took(u, total=45, level="B1-B2", at=NOW, state="done", heard=True):
    a = PlacementAttempt(user_id=u.id, total=total, speaking_score=total, suggested_level=level, created_at=at, details=json.dumps(
        {"v": 2, "state": state, "since": at.isoformat(), "speech_recognised": heard, "criteria": {}, "tasks": []}))
    db.session.add(a)
    db.session.commit()
    return a


def go(app, now=NOW):
    with app.test_request_context():
        return lp.run_level_plans(now)


def write(client, text=None, press=None):
    msg = {"chat": {"id": 777, "type": "private"}}
    update = {"callback_query": {"id": "1", "data": press, "message": msg}} if press else {"message": {**msg, "text": text}}
    assert client.post("/telegram/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()}).status_code == 200


def test_welcome_then_plan_once(app, her, tg):  # noqa: F811
    took(her)
    assert go(app) == 1 and go(app) == 0
    hi, plan = texts(tg[0])
    assert hi == ("أهلًا Sara 🌸 معاك عبير من القلعة.\n\nمبروك، عملتي أول خطوة! مستواك هسي B1، والجاي B2. "
                  "يعني الكلام عندك موجود، والباقي إنك تطوّليه وتقولي رأيك براحتك.\n\n"
                  "جهزت ليك خطة لشهر كامل على مستواك، وبرسلها ليك هسي.\n\n"
                  "بس قولي لي: دايرة الإنجليزي لشنو أكتر، الشغل ولا الدراسة ولا الونسة والسفر؟")
    assert plan.startswith("خطتك من B1 إلى B2 ✨") and "https://castle.example/my-castle/plan" in plan and "/streak_off" in plan
    row = [b["callback_data"] for r in tg[0][0][1]["reply_markup"]["inline_keyboard"] for b in r]
    assert row == ["goal:work", "goal:study", "goal:fun"]


@pytest.mark.parametrize("total,level,cefr,to", [
    (10, "A1-A2", "A1", "A2"), (30, "A1-A2", "A2", "B1"), (45, "B1-B2", "B1", "B2"), (75, "B2-C1", "B2", "C1"), (90, "B2-C1", "C1", None)])
def test_each_level_gets_its_own_words(app, her, tg, total, level, cefr, to):  # noqa: F811
    took(her, total, level)
    go(app)
    hi, plan = texts(tg[0])
    assert f"مستواك هسي {cefr}" in hi and lp.SENTENCE[cefr] in hi and ("والجاي" in hi) == bool(to)
    assert plan.startswith(f"خطتك من {cefr if to else 'B2'} إلى {to or 'C1'}")
    assert "كورس" not in hi + plan                       # no paid course in the first two messages


def test_only_the_range_is_known(app, her, tg):  # noqa: F811
    took(her, total=45, level="A1-A2")                   # the team chose another level than the score says
    go(app)
    hi, plan = texts(tg[0])
    assert "مستواك هسي A1 - A2.\n" in hi and plan.startswith("خطتك من A1")


def test_her_answer_by_button_or_in_words(app, client, her, tg):  # noqa: F811
    took(her, at=utcnow())
    go(app, utcnow())
    tg[0].clear()
    write(client, press="goal:work")
    write(client, press="goal:work")                     # pressed twice: answered once
    write(client, "عشان الدراسة")
    write(client, "الزر ما شغال معاي والله")              # not an answer: to the team
    write(client, "متى كورس B1؟")
    work, study, other, course = texts(tg[0])
    assert work.startswith(lp.GOALS["work"][1]) and work.endswith(lp.INVITE) and study.startswith(lp.GOALS["study"][1])
    assert "خلي مواضيع" not in other and "خطتك من" not in course and len(tg[1]) == 2


def test_she_writes_the_level_she_got_without_an_account(app, client, her, tg):  # noqa: F811
    write(client, "طلع لي a2 🌸")
    write(client, "الشغل")                               # we never asked her
    plan, other = texts(tg[0])
    assert plan.startswith("خطتك من A2 إلى B1") and "خلي مواضيع" not in other


def test_a_new_member_without_a_test_is_welcomed(app, her, tg):  # noqa: F811
    her.created_at = NOW - timedelta(minutes=10)
    db.session.commit()
    assert go(app) == 0                                  # she may be taking it right now
    assert go(app, NOW + timedelta(minutes=30)) == 1 and go(app, NOW + timedelta(minutes=40)) == 0
    [text] = texts(tg[0])
    assert "نورتينا" in text and "https://castle.example/level?ref=telegram" in text
    took(her, at=NOW + timedelta(minutes=50))
    assert go(app, NOW + timedelta(minutes=52)) == 1 and len(texts(tg[0])) == 3


def test_a_quiet_member_is_asked_once_after_two_days(app, her, tg):  # noqa: F811
    took(her)
    her.created_at = NOW - timedelta(days=60)
    db.session.commit()
    assert go(app) == 1 and go(app, NOW + timedelta(days=1)) == 0
    later = NOW + timedelta(days=2, hours=1)
    her.created_at = NOW - timedelta(days=3)             # days 1, 3, 7, 21 write to her: not this one too
    db.session.commit()
    assert go(app, later) == 0
    her.created_at = NOW - timedelta(days=60)
    db.session.add(TaskNudge(user_id=her.id, day=NOW.date(), kind="goal", key="fun", sent_at=NOW + timedelta(hours=1)))
    db.session.commit()
    assert go(app, later) == 0                           # she answered
    TaskNudge.query.filter_by(kind="goal").delete()
    db.session.commit()
    assert go(app, later) == 1 and go(app, later + timedelta(days=1)) == 0
    assert "قدرتي تسجلي الدقيقة الأولى" in texts(tg[0])[-1]


def test_after_thirty_days_the_test_is_free_again(app, her, tg):  # noqa: F811
    a = took(her)
    her.created_at = NOW - timedelta(days=60)
    db.session.add_all([TaskNudge(user_id=her.id, day=NOW.date(), kind="level", key=k) for k in (f"{a.id}:hi", str(a.id))])
    db.session.commit()
    assert go(app, NOW + timedelta(days=29)) == 0
    assert go(app, NOW + timedelta(days=30, hours=1)) == 1 and go(app, NOW + timedelta(days=31)) == 0
    assert "تعيديه مجانًا" in texts(tg[0])[0]


def test_night_only_while_she_is_here(app, her, tg):  # noqa: F811
    a = took(her, at=NIGHT - timedelta(hours=3))
    assert go(app, NIGHT) == 0
    a.created_at = NIGHT - timedelta(minutes=2)
    db.session.commit()
    assert go(app, NIGHT) == 1


def test_earlier_tests_get_it_too_but_only_the_newest_and_within_the_limit(app, her, tg):  # noqa: F811
    took(her, 10, "A1-A2", at=NOW - timedelta(days=20))
    a = took(her, 45, at=NOW - timedelta(days=9))
    busy = [TaskNudge(user_id=her.id, day=NOW.date(), kind="new", key=f"k{i}") for i in range(3)]
    db.session.add_all(busy)
    db.session.commit()
    assert go(app) == 0
    assert go(app, NOW + timedelta(days=1)) == 1 and go(app, NOW + timedelta(days=2)) == 0
    hi, _ = texts(tg[0])
    assert "مبروك! مستواك هسي B1" in hi                   # not her first test
    TaskNudge.query.delete()
    a.created_at = NOW - timedelta(days=36)
    db.session.commit()
    assert go(app) == 0


def test_who_is_left_out(app, her, tg):  # noqa: F811
    a = took(her, heard=False)                                     # no level was found
    assert go(app) == 0
    a.details = json.dumps({"v": 2, "state": "working", "since": NOW.isoformat(), "tasks": []})
    db.session.commit()
    assert go(app) == 0
    db.session.delete(a)
    took(her)
    for field, value in (("telegram_chat_id", None), ("telegram_reminders", False), ("streak_reminders", False)):
        old = getattr(her.profile, field)
        setattr(her.profile, field, value)
        db.session.commit()
        assert go(app) == 0, field
        setattr(her.profile, field, old)
    db.session.commit()
    app.config["LEVEL_PLANS"] = False
    assert go(app) == 0
    app.config["LEVEL_PLANS"] = True
    assert go(app) == 1


def test_tried_again_when_telegram_is_down(app, her, tg, monkeypatch):  # noqa: F811
    took(her)
    real = bot.deliver
    monkeypatch.setattr(bot, "deliver", lambda *a, **k: bot.UNREACHED)
    assert go(app) == 0 and TaskNudge.query.count() == 0
    monkeypatch.setattr(bot, "deliver", lambda *a, **k: real(*a, **k) if k.get("rows") else bot.UNREACHED)
    go(app)
    monkeypatch.setattr(bot, "deliver", real)
    assert go(app) == 1 and len(texts(tg[0])) == 2       # the welcome is not repeated, only the plan was missing


def test_the_result_page_offers_telegram_until_she_linked_it(app, client, her, tg):  # noqa: F811
    a = took(her)
    login(client, "member@t.dev")
    assert 'id="telegram-plan"' not in client.get(f"/placement/result/{a.id}").get_data(as_text=True)
    her.profile.telegram_chat_id = None
    db.session.commit()
    assert 'id="telegram-plan"' in client.get(f"/placement/result/{a.id}").get_data(as_text=True)
