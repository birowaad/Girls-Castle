"""Telegram reminders and course-completion certificates."""
from datetime import date, datetime, timedelta

import pytest

from app.extensions import db
from app.models import (Batch, Event, EventRSVP, ReminderLog, Notification, User, Enrollment, Certificate, CourseModule, Lesson,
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
    # access="all": on Monday and Friday evenings, 20 hours ahead is a paid-course session time (app/events/exclusive.py)
    ev = Event(kind="official", title="Grammar Spot", starts_at=start, created_by_id=data["admin"], is_published=True, access="all")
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


@pytest.mark.parametrize("lang, now, word, wrong", [
    # the session is on Saturday 2026-12-26 at 19:30 in Sudan, 20:30 in Makkah (17:30 UTC)
    ("ar", datetime(2026, 12, 25, 17, 31), "غدًا", "اليوم"),      # booked early: the evening before
    ("ar", datetime(2026, 12, 25, 21, 59), "غدًا", "اليوم"),      # 23:59 in Sudan
    ("ar", datetime(2026, 12, 25, 22, 0), "اليوم", "غدًا"),       # midnight in Sudan, still the 25th in UTC
    ("ar", datetime(2026, 12, 26, 15, 0), "اليوم", "غدًا"),       # booked a few hours before
    ("en", datetime(2026, 12, 25, 17, 31), "is tomorrow", "today"),
    ("en", datetime(2026, 12, 26, 15, 0), "is today", "tomorrow"),
])
def test_day_reminder_names_the_right_day(app, client, data, tg, lang, now, word, wrong):
    from app.telegram.reminders import run_due_reminders
    u = db.session.get(User, data["member"])
    u.profile.telegram_chat_id, u.preferred_language = "555", lang
    ev = Event(kind="official", title="Hello", starts_at=datetime(2026, 12, 26, 17, 30), created_by_id=data["admin"],
               access="all",       # Saturday 7:30 pm in Sudan is a paid-course time (test_paid_sessions.py)
               is_published=True)
    db.session.add(ev); db.session.flush(); db.session.add(EventRSVP(event_id=ev.id, user_id=u.id)); db.session.commit()
    with app.test_request_context():
        assert run_due_reminders(now=now) == 1
        assert run_due_reminders(now=now + timedelta(hours=1)) == 0   # crossing midnight never sends it again
    text = tg[-1][1]["text"]
    assert word in text and wrong not in text
    assert ("8:30 م بتوقيت مكة" if lang == "ar" else "8:30 PM Makkah time") in text


@pytest.mark.parametrize("zone, now, word, when", [
    (120, datetime(2026, 12, 26, 15, 0), "اليوم", "7:30 م بتوقيت السودان"),
    (180, datetime(2026, 12, 26, 15, 0), "اليوم", "7:30 م بتوقيت السودان (8:30 م بتوقيتك)"),
    (180, datetime(2026, 12, 25, 21, 30), "اليوم", "بتوقيتك"),      # past midnight for her, not yet in Sudan
    (-300, datetime(2026, 12, 26, 4, 0), "غدًا", "(12:30 م بتوقيتك)"),   # 23:00 on the 25th for her
])
def test_reminder_in_her_own_zone(app, data, tg, zone, now, word, when):
    from app.telegram.reminders import run_due_reminders
    u = db.session.get(User, data["member"])
    u.profile.telegram_chat_id, u.profile.tz_offset, u.preferred_language = "555", zone, "ar"
    ev = Event(kind="official", title="Hello", starts_at=datetime(2026, 12, 26, 17, 30), created_by_id=data["admin"],
               access="all",       # Saturday 7:30 pm in Sudan is a paid-course time (test_paid_sessions.py)
               is_published=True)
    db.session.add(ev); db.session.flush(); db.session.add(EventRSVP(event_id=ev.id, user_id=u.id)); db.session.commit()
    with app.test_request_context():
        assert run_due_reminders(now=now) == 1
    text = tg[-1][1]["text"]
    assert word in text and when in text and "مكة" not in text
    note = Notification.query.filter(Notification.user_id == u.id, Notification.message_key.like("notif.reminder_%")).one()
    assert when in note.param_dict()["when_ar"] and "مكة" not in note.param_dict()["when_ar"]


@pytest.mark.parametrize("lang", ["ar", "en"])
def test_in_platform_reminder_has_no_relative_day(app, lang):
    """She may read it a day later, when "tomorrow" is wrong. reminder_24h is the key of notifications sent before."""
    from app.i18n import translate
    for key in ("today", "tomorrow", "24h"):
        text = translate(f"notif.reminder_{key}", lang, title="Hello", when="WHEN")
        assert "Hello" in text and ("WHEN" in text or key == "24h")
        assert not any(w in text for w in ("اليوم", "غدًا", "today", "tomorrow"))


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


def _end_batch(data, days=0):
    b = db.session.get(Batch, data["batch"])
    b.start_date, b.end_date = date.today() - timedelta(days=40), date.today() - timedelta(days=days)
    db.session.commit()


def test_certificate_after_all_lessons(app, client, data):
    p, ids = _course(data)
    _end_batch(data)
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
    db.session.add(Enrollment(user_id=data["member2"], batch_id=data["batch"], status="active")); db.session.commit()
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


def _finish(client, ids):
    for i in ids:
        client.post(f"/courses/lesson/{i}/progress", json={"status": "completed", "seconds": 300})


def _ready(data):
    return Notification.query.filter_by(user_id=data["member"], message_key="notif.certificate_ready").count()


def test_no_certificate_in_the_first_days(app, client, data):
    """Everything open so far is done, but the course runs for weeks: no certificate, no notification, no medal."""
    from app.achievement import course_progress
    p, ids = _course(data)                          # the batch started today and ends in 30 days
    login(client, "member@t.dev")
    _finish(client, ids)
    url = f"/courses/{p.slug}/certificate"
    assert _ready(data) == 0 and client.get(url).status_code == 302
    client.post(url, data={"name": "Mona Ahmed Osman"})
    assert Certificate.query.count() == 0
    end = db.session.get(Batch, data["batch"]).end_date
    page = client.get(f"/courses/{p.slug}").get_data(as_text=True)
    assert url not in page and str(end.year) in page
    assert not course_progress(db.session.get(User, data["member"]), p.id)["complete"]


def test_lessons_still_to_open_block_the_certificate(app, client, data):
    from app.courses.completion import state
    from app.telegram_import import HOLD_DATE
    p, ids = _course(data)
    _end_batch(data)
    later = Lesson(module=p.modules[0], kind="video", title_en="Later", title_ar="لاحقًا", publish_at=utcnow() + timedelta(days=3))
    draft = Lesson(module=p.modules[0], kind="video", title_en="Draft", title_ar="مسودة", publish_at=HOLD_DATE)
    db.session.add_all([later, draft]); db.session.commit()
    login(client, "member@t.dev")
    _finish(client, ids)
    st = state(data["member"], p)
    assert not st["finished"] and st["left"] == 1       # the draft without a date does not count in an ended batch
    later.publish_at = utcnow(); db.session.commit()
    _finish(client, [later.id])
    assert state(data["member"], p)["finished"] and _ready(data) == 1
    p.tower = 2; db.session.commit()                    # a free course has no end date: the draft counts
    assert not state(data["member"], p)["finished"]


def test_told_once_when_the_batch_ends(app, client, data):
    from app.courses.completion import announce_certificates
    p, ids = _course(data)
    login(client, "member@t.dev")
    _finish(client, ids)
    with app.test_request_context():
        assert announce_certificates() == 0
        _end_batch(data)
        assert announce_certificates() == 1 and announce_certificates() == 0
    assert _ready(data) == 1


def test_certificate_claimed_too_early_is_renewed_at_the_end(app, client, data):
    p, ids = _course(data)
    login(client, "member@t.dev")
    _finish(client, ids)
    cert = Certificate(user_id=data["member"], program_id=p.id, code="GC-EARLY", name="Mona", lessons_done=2)
    db.session.add(cert); db.session.commit()
    url = f"/courses/{p.slug}/certificate"
    link = "/certificate/GC-EARLY"
    for key, to in (("notif.certificate_ready", url), ("notif.certificate", link)):
        db.session.add(Notification(user_id=data["member"], message_key=key, link=to, params="program=X|program_ar=X"))
    db.session.commit()

    def shown(path):
        r = client.get(path)
        assert r.status_code == 200, path
        html = r.get_data(as_text=True)
        return link in html or f'href="{url}"' in html
    # she sees it nowhere: home page, course page, bell; its link leads back to the course, and is closed to others
    assert not any(shown(x) for x in ("/my-castle/", f"/courses/{p.slug}", "/courses/mine", f"/my-castle/members/{data['member']}"))
    assert client.get(link).headers["Location"].endswith(url)
    assert client.get(url).headers["Location"].endswith(f"/courses/{p.slug}")
    client.post("/auth/logout")
    assert client.get(link).status_code == 404 and client.get(link + "/signature/founder.png").status_code == 404

    def switch(email):
        client.post("/auth/logout"); login(client, email)
    switch("trainer@t.dev")
    assert "chip" in client.get("/admin/certificates").get_data(as_text=True).split("GC-EARLY")[-1].split("</tr>")[0]
    client.post("/admin/certificates", data={"action": "revoke", "cert_id": cert.id})
    switch("member@t.dev")
    assert "/courses/" in client.get(url).headers["Location"]
    cert.created_at = utcnow() - timedelta(days=5); db.session.commit()
    _end_batch(data)
    assert client.get(url).status_code == 200
    client.post(url, data={"name": "Mona Ahmed"})
    cert = Certificate.query.one()
    assert cert.code == "GC-EARLY" and cert.name == "Mona Ahmed" and not cert.revoked
    assert shown("/my-castle/") and client.get(link).status_code == 200
    # cancelled after a genuine finish: stays cancelled
    switch("trainer@t.dev")
    client.post("/admin/certificates", data={"action": "revoke", "cert_id": cert.id})
    switch("member@t.dev")
    client.post(url, data={"name": "Mona Ahmed"})
    assert db.session.get(Certificate, cert.id).revoked


def test_only_early_certificate_notifications_are_deleted(app, data):
    from app.courses.completion import delete_early_notifications
    p, _ = _course(data)                            # the member's batch is still running
    ready = f"/courses/{p.slug}/certificate"
    db.session.add_all([Certificate(user_id=data["member"], program_id=p.id, code="GC-EARLY"),
                        Certificate(user_id=data["member"], batch_id=data["batch"], program_id=p.id, code="GC-TEAM",
                                    issued_by_id=data["admin"])])

    def note(key, link, days_ago=0):
        n = Notification(user_id=data["member"], message_key=key, link=link, created_at=utcnow() - timedelta(days=days_ago))
        db.session.add(n); db.session.commit()
        return n.id
    early = {note("notif.certificate_ready", ready), note("notif.certificate", "/certificate/GC-EARLY")}
    keep = {note("notif.certificate", "/certificate/GC-TEAM"), note("notif.new_lesson", f"/courses/{p.slug}")}
    assert delete_early_notifications() == 2 and delete_early_notifications() == 0
    left = {i for (i,) in db.session.query(Notification.id)}
    assert keep <= left and not early & left and Certificate.query.count() == 2
    _end_batch(data, days=3)                        # sent after the batch ended: she really finished
    done = note("notif.certificate_ready", ready, days_ago=1)
    assert delete_early_notifications() == 0 and db.session.get(Notification, done)
