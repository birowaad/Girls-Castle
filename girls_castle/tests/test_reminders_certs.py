"""Telegram reminders and course-completion certificates."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import (Event, EventRSVP, ReminderLog, Notification, User, Enrollment, Certificate, CourseModule, Lesson,
                        Program)
from app.models.base import utcnow
from app.telegram import bot
from tests.conftest import login


@pytest.fixture()
def tg(app, monkeypatch):
    app.config.update(TELEGRAM_BOT_TOKEN="123:ABC", TELEGRAM_BOT_USERNAME="GirlsCastleBot", SITE_URL="https://castle.example")
    sent = []
    monkeypatch.setattr(bot, "call", lambda method, payload, timeout=8: sent.append((method, payload)) or {"ok": True})
    return sent


def test_link_and_webhook(app, client, data, tg):
    login(client, "member@t.dev")
    r = client.get("/my-castle/telegram/link")
    assert r.status_code == 302 and r.headers["Location"].startswith("https://t.me/GirlsCastleBot?start=")
    token = r.headers["Location"].split("start=")[1]
    update = {"message": {"chat": {"id": 555, "type": "private"}, "text": f"/start {token}"}}
    assert client.post("/telegram/webhook", json=update).status_code == 403  # no secret header
    assert client.post("/telegram/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"}).status_code == 403
    ok = client.post("/telegram/webhook", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})
    assert ok.status_code == 200
    pr = db.session.get(User, data["member"]).profile
    assert pr.telegram_chat_id == "555" and pr.telegram_link_token is None
    assert tg[-1][0] == "sendMessage" and tg[-1][1]["chat_id"] == "555"
    # the used token can't link someone else
    client.post("/telegram/webhook", json={"message": {"chat": {"id": 777, "type": "private"}, "text": f"/start {token}"}},
                headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})
    assert db.session.get(User, data["member"]).profile.telegram_chat_id == "555"
    # /stop unlinks
    client.post("/telegram/webhook", json={"message": {"chat": {"id": 555, "type": "private"}, "text": "/stop"}},
                headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})
    assert db.session.get(User, data["member"]).profile.telegram_chat_id is None


def test_reminders_sent_once_each(app, data, tg):
    from app.telegram.reminders import run_due_reminders
    u = db.session.get(User, data["member"]); u.profile.telegram_chat_id = "555"; db.session.commit()
    start = utcnow() + timedelta(hours=20)
    ev = Event(kind="official", title="Grammar Spot", starts_at=start, created_by_id=data["admin"], is_published=True)
    db.session.add(ev); db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=u.id)); db.session.commit()
    with app.test_request_context():
        assert run_due_reminders() == 1
        assert run_due_reminders() == 0  # never twice
        assert run_due_reminders(now=start - timedelta(minutes=20)) == 1  # 30-minute reminder
        assert run_due_reminders(now=start - timedelta(minutes=10)) == 0
    kinds = sorted(r.kind for r in ReminderLog.query.all())
    assert kinds == ["24h", "30m"] and all(r.telegram_ok for r in ReminderLog.query.all())
    assert Notification.query.filter(Notification.user_id == u.id, Notification.message_key.like("notif.reminder_%")).count() == 2
    texts = [p["text"] for m, p in tg if m == "sendMessage"]
    assert any("Grammar Spot" in x for x in texts) and tg[-1][1]["reply_markup"]["inline_keyboard"][0][0]["url"].startswith("https://castle.example")


def test_paused_reminders_still_notify_in_app(app, data, tg):
    from app.telegram.reminders import run_due_reminders
    u = db.session.get(User, data["member"]); u.profile.telegram_chat_id = "555"; u.profile.telegram_reminders = False
    ev = Event(kind="official", title="Club", starts_at=utcnow() + timedelta(minutes=20), created_by_id=data["admin"], is_published=True)
    db.session.add(ev); db.session.flush(); db.session.add(EventRSVP(event_id=ev.id, user_id=u.id)); db.session.commit()
    with app.test_request_context():
        assert run_due_reminders() == 1
    assert not [m for m, p in tg if m == "sendMessage"]
    assert Notification.query.filter_by(user_id=u.id, message_key="notif.reminder_30m").count() == 1


def _course(data, n=2):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    lessons = [Lesson(module=m, kind="video", title_en=f"L{i}", title_ar=f"د{i}", video_url="https://youtu.be/aqz-KE-bpKQ", position=i)
               for i in range(n)]
    db.session.add_all([m, *lessons]); db.session.commit()
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()
    return p, [ls.id for ls in lessons]


def test_certificate_after_all_lessons(app, client, data):
    p, ids = _course(data)
    login(client, "member@t.dev")
    r = client.get(f"/courses/{p.slug}/certificate")
    assert r.status_code == 302 and Certificate.query.count() == 0  # not yet
    for i in ids:
        client.post(f"/courses/lesson/{i}/progress", json={"status": "completed", "seconds": 300})
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.certificate_ready").count() == 1
    assert client.get(f"/courses/{p.slug}/certificate").status_code == 200
    r = client.post(f"/courses/{p.slug}/certificate", data={"name": "Mona Ahmed Osman"})
    cert = Certificate.query.one()
    assert r.headers["Location"].endswith(f"/certificate/{cert.code}")
    assert cert.name == "Mona Ahmed Osman" and cert.program_id == p.id and cert.lessons_done == 2
    page = client.get(f"/certificate/{cert.code}").get_data(as_text=True)
    assert "Mona Ahmed Osman" in page and "Certificate of Completion" in page and "<svg" in page  # QR code
    # claiming again just shows the same certificate
    client.post(f"/courses/{p.slug}/certificate", data={"name": "Other"})
    assert Certificate.query.count() == 1


def test_trainer_issues_and_revokes(app, client, data):
    login(client, "trainer@t.dev")
    client.post("/admin/certificates", data={"action": "issue", "email": "member2@t.dev", "program_id": data["program"]})
    cert = Certificate.query.one()
    assert cert.issued_by_id == data["trainer"]
    client.post("/admin/certificates", data={"action": "revoke", "cert_id": cert.id})
    assert "VOID" in client.get(f"/certificate/{cert.code}").get_data(as_text=True)
    client.post("/auth/logout"); login(client, "member@t.dev")
    assert client.post("/admin/certificates", data={"action": "issue", "email": "member@t.dev",
                                                    "program_id": data["program"]}).status_code in (302, 403)
    assert Certificate.query.count() == 1
