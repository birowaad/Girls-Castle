"""Daily course tasks on Telegram: new tasks, cheers, evening nudge, help offer, limits and switches."""
import io
import urllib.error
from datetime import date, datetime, timedelta

import pytest

from app.extensions import db
from app.models import (Batch, CourseModule, Enrollment, Lesson, LessonProgress, Notification, TaskHelpRequest, TaskNudge,
                        User)
from app.models.base import utcnow
from app.telegram import absence, bot, team
from app.telegram import task_nudges as tn
from tests.conftest import login

DAY = datetime(2027, 1, 12)     # a Tuesday; times below are UTC, the student is in Sudan (UTC+2)
MORNING, EVENING = DAY + timedelta(hours=7), DAY + timedelta(hours=17)


@pytest.fixture
def tg(app, monkeypatch):
    app.config.update(TELEGRAM_BOT_TOKEN="123:ABC", TELEGRAM_BOT_USERNAME="GirlsCastleBot", SITE_URL="https://castle.example")
    sent, alerts = [], []
    monkeypatch.setattr(bot, "call", lambda method, payload, timeout=8: sent.append((method, payload)) or {"ok": True})
    monkeypatch.setattr(team, "alert", lambda key, text: alerts.append((key, text)) or True)
    return sent, alerts


@pytest.fixture
def student(data):
    b = db.session.get(Batch, data["batch"])
    b.start_date, b.end_date, b.status = (DAY - timedelta(days=30)).date(), (DAY + timedelta(days=30)).date(), "running"
    u = db.session.get(User, data["member"])
    u.preferred_language = "ar"
    u.profile.country, u.profile.telegram_chat_id, u.profile.telegram_username = "sudan", "777", "sara_member"
    u.last_seen_at = DAY
    db.session.add(Enrollment(user_id=u.id, batch_id=b.id, status="active", created_at=DAY - timedelta(days=30)))
    db.session.add(CourseModule(program_id=b.program_id, title_en="W", title_ar="أ"))
    db.session.commit()
    return u


def task(title, opens=DAY + timedelta(hours=5), due=None, **kw):
    ls = Lesson(module_id=CourseModule.query.first().id, kind=kw.pop("kind", "task"), title_ar=title, title_en=title + " en",
                publish_at=opens, due_at=due, **kw)
    db.session.add(ls)
    db.session.commit()
    return ls


def finish(user, ls, at):
    db.session.add(LessonProgress(user_id=user.id, lesson_id=ls.id, status="completed", completed_at=at))
    db.session.commit()


def run(app, now):
    with app.test_request_context():
        return tn.run_task_nudges(now)


def texts(sent):
    return [p["text"] for m, p in sent if m == "sendMessage"]


def test_new_tasks_come_in_one_message_once(app, student, tg):
    sent, _ = tg
    task("تحدي <الثلاثاء>", due=DAY + timedelta(days=1, hours=6))
    task("شادوينق", kind="video", slot="shadowing", due=DAY + timedelta(days=1, hours=6))
    task("ملخص", slot="presentation", due=DAY + timedelta(days=2, hours=6))
    assert run(app, MORNING) == 1 and run(app, MORNING + timedelta(minutes=10)) == 0
    [msg] = texts(sent)
    assert "Sara" in msg and "تحدي &lt;الثلاثاء&gt;" in msg and "🎧 شادوينق" in msg and "/tasks_off" in msg
    assert msg.count("آخر موعد بكرة 8:00 ص\n") == 2 and "آخر موعد يوم الخميس 8:00 ص\n" in msg      # her clock: Sudan
    button = sent[0][1]["reply_markup"]["inline_keyboard"][0][0]
    assert button["url"] == "https://castle.example/courses/speaking-course"


def test_a_task_added_later_gets_its_own_message_up_to_the_limit(app, student, tg):
    sent, _ = tg
    for i in range(3):
        task(f"مهمة{i}", opens=MORNING + timedelta(hours=i))
        run(app, MORNING + timedelta(hours=i, minutes=5))
    assert len(texts(sent)) == 2 and "مهمة1" in texts(sent)[1] and "مهمة0" not in texts(sent)[1]
    assert run(app, EVENING) == 1                       # the third waits for the evening message
    assert "مهمة2" in texts(sent)[2]
    assert run(app, EVENING + timedelta(hours=1)) == 0


def test_quiet_hours_follow_her_own_time_zone(app, student, tg):
    task("مهمة")
    assert run(app, DAY + timedelta(hours=3, minutes=30)) == 0      # 5:30 in Sudan
    student.profile.tz_offset = -300
    db.session.commit()
    assert run(app, DAY + timedelta(hours=10, minutes=30)) == 0     # 5:30 in New York
    assert run(app, DAY + timedelta(hours=11, minutes=10)) == 1


def test_cheer_when_all_done_and_mention_of_the_evening_message(app, student, tg):
    sent, _ = tg
    a, b = task("أولى"), task("ثانية")
    run(app, MORNING)
    finish(student, a, MORNING)
    assert run(app, EVENING) == 1
    assert "خلصتي 1 من 2" in texts(sent)[-1] and "ثانية" in texts(sent)[-1] and "أولى" not in texts(sent)[-1]
    finish(student, b, EVENING)
    assert run(app, EVENING + timedelta(minutes=10)) == 1
    assert TaskNudge.query.filter_by(kind="done").count() == 1
    assert run(app, EVENING + timedelta(minutes=20)) == 0


def test_late_finish_is_cheered_with_the_next_tasks(app, student, tg):
    sent, _ = tg
    y = task("أمس", opens=DAY - timedelta(hours=19))
    finish(student, y, DAY - timedelta(hours=3, minutes=30))
    task("اليوم")
    run(app, MORNING)
    assert "أمس خلصتي كل مهامك" in texts(sent)[0]


def test_finishing_before_the_morning_deadline_counts_for_yesterday(app, student, tg):
    sent, _ = tg
    y = task("أمس", opens=DAY - timedelta(hours=19), due=DAY + timedelta(hours=6))
    finish(student, y, DAY + timedelta(hours=5, minutes=50))        # 7:50 in Sudan, ten minutes before the deadline
    task("اليوم", due=DAY + timedelta(days=1, hours=6))
    run(app, MORNING)
    assert "أمس خلصتي كل مهامك" in texts(sent)[0]


def test_deadline_shows_sudan_time_then_hers(app, student, tg):
    sent, _ = tg
    student.profile.tz_offset = 180
    task("مهمة", due=DAY + timedelta(days=1, hours=6))
    run(app, MORNING)
    assert "آخر موعد بكرة 8:00 ص بتوقيت السودان (9:00 ص بتوقيتك)" in texts(sent)[0]


def _pile(n=3):
    return [task(f"قديمة{i}", opens=DAY - timedelta(days=i + 2), due=DAY - timedelta(days=i + 1)) for i in range(n)]


def _press(app, choice, chat="777"):
    return app.test_client().post("/telegram/webhook", json={"callback_query": {
        "id": "9", "data": "help:" + choice, "message": {"chat": {"id": int(chat), "type": "private"}}}},
        headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})


def test_help_offer_then_request_reaches_trainer_and_team(app, client, student, data, tg, monkeypatch):
    sent, alerts = tg
    _pile()
    assert run(app, EVENING) == 1
    assert "3 مهام" in texts(sent)[0]
    assert [r[0]["callback_data"] for r in sent[0][1]["reply_markup"]["inline_keyboard"]] == ["help:tasks", "help:time", "help:ok"]
    assert run(app, EVENING + timedelta(days=1)) == 0           # not every evening
    monkeypatch.setattr(tn, "utcnow", lambda: EVENING)
    assert _press(app, "time").status_code == 200
    req = TaskHelpRequest.query.one()
    assert (req.reason, req.waiting, req.status) == ("time", 3, "open")
    assert "وصل طلبك" in texts(sent)[-1] and "Sara Member @sara_member" in alerts[0][1]
    assert [n.user_id for n in Notification.query.filter_by(message_key="notif.task_help")] == [data["trainer"]]
    _press(app, "tasks")
    assert TaskHelpRequest.query.count() == 1 and "واصل من قبل" in texts(sent)[-1]

    login(client, "trainer2@t.dev")                             # another trainer: neither sees nor closes it
    assert "Sara Member" not in client.get("/admin/follow-up").get_data(as_text=True)
    assert client.post(f"/admin/follow-up/help/{req.id}/done").status_code == 403
    client.post("/auth/logout")
    client = app.test_client()
    login(client, "trainer@t.dev")
    assert 'id="help"' in client.get("/admin/follow-up").get_data(as_text=True)
    client.post(f"/admin/follow-up/help/{req.id}/done")
    assert db.session.get(TaskHelpRequest, req.id).status == "done"


def test_ok_button_and_strangers_open_nothing(app, student, tg):
    _press(app, "ok")
    _press(app, "tasks", chat="555")
    assert TaskHelpRequest.query.count() == 0


def test_backlog_leaves_out_closed_live_and_before_she_joined(app, student, tg):
    task("مقفولة", opens=DAY - timedelta(days=13), due=DAY - timedelta(days=12))
    task("حصة", opens=DAY - timedelta(days=2), due=DAY - timedelta(days=1), slot="live")
    _pile(2)
    assert run(app, EVENING) == 0
    task("ثالثة", opens=DAY - timedelta(days=5))
    Enrollment.query.first().created_at = DAY - timedelta(days=4)
    db.session.commit()
    assert run(app, EVENING) == 0
    Enrollment.query.first().created_at = DAY - timedelta(days=9)
    db.session.commit()
    assert run(app, EVENING) == 1


def test_absence_message_and_long_absence_silence_the_tasks(app, student, tg):
    _pile()
    db.session.add(absence.AbsenceNudge(user_id=student.id, anchor=DAY.date(), step=3, telegram_ok=True,
                                        sent_at=EVENING - timedelta(minutes=5)))
    db.session.commit()
    assert run(app, EVENING) == 0
    db.session.query(absence.AbsenceNudge).delete()
    student.last_seen_at = student.created_at = DAY - timedelta(days=8)
    student.last_login_at = None
    db.session.commit()
    task("جديدة")
    assert run(app, EVENING) == 0


def test_switches(app, client, student, tg):
    sent, _ = tg
    task("مهمة")
    say = lambda text: app.test_client().post("/telegram/webhook", json={
        "message": {"chat": {"id": 777, "type": "private"}, "text": text}},
        headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})
    say("/tasks_off")
    assert run(app, MORNING) == 0 and student.profile.telegram_reminders
    say("/tasks_on")
    login(client, "member@t.dev")
    client.post("/my-castle/telegram/settings", data={"action": "tasks_toggle"})
    assert run(app, MORNING) == 0
    client.post("/my-castle/telegram/settings", data={"action": "tasks_toggle"})
    assert run(app, MORNING) == 1


def test_weekly_plan_of_another_batch_is_not_sent(app, student, tg):
    task("خطة", week_no=1, weekday=1, slot="challenge")
    assert run(app, MORNING) == 0


def test_browser_time_zone_is_remembered(app, client, data):
    client.set_cookie("tzo", "120")
    login(client, "member@t.dev")
    u = db.session.get(User, data["member"])
    u.last_seen_at = None
    db.session.commit()
    client.get("/")
    assert db.session.get(User, data["member"]).profile.tz_offset == 120


def test_weekly_task_opened_at_night_is_announced_at_six_her_time(app, student, tg):
    sent, _ = tg
    student.profile.tz_offset = 120                                 # Sudan
    db.session.commit()
    task("تحدي الثلاثاء", opens=DAY - timedelta(hours=3))           # midnight in Riyadh
    assert run(app, DAY + timedelta(hours=3, minutes=14)) == 0      # open on the site, 5:14 in Sudan
    assert run(app, DAY + timedelta(hours=3, minutes=59)) == 0
    assert run(app, DAY + timedelta(hours=4)) == 1
    assert "تحدي الثلاثاء" in texts(sent)[0]


def test_task_added_by_hand_without_a_date_is_announced(app, client, student, data, tg, monkeypatch):
    sent, _ = tg
    monkeypatch.setattr(tn, "WAKING", (0, 24))
    batch = db.session.get(Batch, data["batch"])
    batch.start_date, batch.end_date = date.today() - timedelta(days=5), date.today() + timedelta(days=30)
    student.last_seen_at = utcnow()
    db.session.commit()
    module = CourseModule.query.filter_by(program_id=batch.program_id).first()
    login(client, "admin@t.dev")
    r = client.post(f"/admin/programs/{batch.program_id}/content", data={
        "action": "lesson", "module_id": module.id, "kind": "task", "title_ar": "مهمة الأحد", "title_en": "Sunday task",
        "publish_at": ""})
    assert r.status_code == 302
    assert run(app, utcnow()) == 1
    assert "مهمة الأحد" in texts(sent)[0]


def test_cheer_still_waits_for_eight(app, student, tg):
    ls = task("مهمة", opens=DAY - timedelta(hours=3))
    finish(student, ls, DAY + timedelta(hours=4))
    assert run(app, DAY + timedelta(hours=5)) == 0                  # 7:00 in Sudan
    assert run(app, DAY + timedelta(hours=6)) == 1


def _flaky(monkeypatch, *errors):
    """Telegram fails with these errors first, then works. Returns the messages that got through."""
    left, got = list(errors), []

    def call(method, payload, timeout=8):
        if left:
            raise left.pop(0)
        got.append((method, payload))
        return {"ok": True}
    monkeypatch.setattr(bot, "call", call)
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    return got


def _http(code, body=b"{}"):
    return urllib.error.HTTPError("https://api.telegram.org", code, "x", {}, io.BytesIO(body))


def test_a_short_network_problem_does_not_lose_the_message(app, student, tg, monkeypatch):
    task("مهمة")
    got = _flaky(monkeypatch, OSError("down"), _http(429, b'{"parameters": {"retry_after": 3}}'))
    assert run(app, MORNING) == 1 and "مهمة" in texts(got)[0]
    assert TaskNudge.query.filter_by(kind="new").one().telegram_ok


def test_when_telegram_is_down_the_next_round_tries_again(app, student, tg, monkeypatch):
    task("أولى"), task("ثانية")
    got = _flaky(monkeypatch, *[OSError("down")] * 3)
    assert run(app, MORNING) == 0 and TaskNudge.query.count() == 0
    assert run(app, MORNING + timedelta(minutes=10)) == 1
    assert "أولى" in texts(got)[0] and "ثانية" in texts(got)[0]


def test_a_blocked_bot_is_not_tried_again(app, student, tg, monkeypatch):
    task("مهمة")
    got = _flaky(monkeypatch, _http(403))
    run(app, MORNING)
    assert not TaskNudge.query.filter_by(kind="new").one().telegram_ok
    assert run(app, MORNING + timedelta(minutes=10)) == 0 and got == []


def test_follow_up_page_shows_the_last_task_message(app, client, student, data, tg, monkeypatch):
    batch = db.session.get(Batch, data["batch"])
    batch.start_date, batch.end_date = date.today() - timedelta(days=5), date.today() + timedelta(days=30)
    db.session.commit()
    monkeypatch.setattr(tn, "WAKING", (0, 24))
    monkeypatch.setattr(tn, "NEW_FROM", 0)
    student.last_seen_at = utcnow()
    task("أولى", opens=utcnow() - timedelta(minutes=5)), task("ثانية", opens=utcnow() - timedelta(minutes=5))
    assert run(app, utcnow()) == 1
    login(client, "admin@t.dev")
    client.set_cookie("lang", "en")
    page = client.get("/admin/follow-up").get_data(as_text=True)
    assert "New tasks: 2" in page or "مهام جديدة: 2" in page


def test_typed_opening_time_is_riyadh_time_and_can_be_emptied(app, client, student, data):
    module = CourseModule.query.first()
    login(client, "admin@t.dev")
    url = f"/admin/programs/{module.program_id}/content"
    form = {"action": "lesson", "module_id": module.id, "kind": "task", "title_ar": "مهمة", "title_en": "Task"}
    client.post(url, data={**form, "publish_at": "2099-01-12T08:00"})
    ls = Lesson.query.one()
    assert ls.publish_at == datetime(2099, 1, 12, 5)
    assert 'value="2099-01-12T08:00"' in client.get(f"{url}?edit={ls.id}").get_data(as_text=True)
    client.post(url, data={**form, "lesson_id": ls.id, "publish_at": ""})       # "publish now" after all
    opened = ls.publish_at
    assert abs(utcnow() - opened) < timedelta(minutes=1)
    client.post(url, data={**form, "lesson_id": ls.id, "publish_at": ""})       # already open: not announced again
    assert ls.publish_at == opened
