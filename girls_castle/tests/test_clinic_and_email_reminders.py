"""Absence reminders by email + for all members, and the Tower 1 grammar / pronunciation clinic."""
from datetime import date, timedelta

import pytest

from app.extensions import db
from app.models import AbsenceNudge, Batch, Enrollment, Notification, Session, SkillRequest, User
from app.models.base import utcnow
from app.telegram import absence, bot, team
from app import services
from tests.conftest import login


@pytest.fixture
def mail(app, monkeypatch):
    app.config.update(MAIL_SERVER="smtp.example", TELEGRAM_BOT_TOKEN="123:ABC", TELEGRAM_BOT_USERNAME="GirlsCastleBot",
                      SITE_URL="https://castle.example")
    sent, tg, alerts = [], [], []
    monkeypatch.setattr(services, "send_mail", lambda to, subject, body, reply_to=None, headers=None:
                        sent.append((to, subject, body, headers)) or True)
    monkeypatch.setattr(bot, "call", lambda method, payload, timeout=8: tg.append((method, payload)) or {"ok": True})
    monkeypatch.setattr(team, "alert", lambda key, text: alerts.append((key, text)) or True)
    return sent, tg, alerts


def _away(uid, days):
    u = db.session.get(User, uid)
    u.last_seen_at = u.last_login_at = u.created_at = utcnow() - timedelta(days=days)
    u.preferred_language = "ar"
    db.session.commit()
    return u


def _student(data, days):
    b = db.session.get(Batch, data["batch"])
    b.start_date, b.status = date.today() - timedelta(days=40), "running"
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status="active"))
    db.session.commit()
    return _away(data["member"], days)


def test_student_gets_email_with_telegram_link_and_stop(app, data, mail):
    sent, tg, alerts = mail
    _student(data, 2)
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 1
    to, subject, body, headers = sent[0]
    assert to == "member@t.dev" and "اشتقنا" in subject
    assert "افتقدناكي" in body and "/my-castle/telegram/link" in body and "/reminders/email/stop/" in body
    assert headers["List-Unsubscribe"].startswith("<https://castle.example/reminders/email/stop/")
    assert not tg                                      # not linked: Telegram cannot write first
    row = AbsenceNudge.query.one()
    assert row.email_ok and not row.telegram_ok
    assert "📧" in alerts[0][1]


def test_member_without_course_gets_lighter_ladder(app, data, mail):
    sent, _, alerts = mail
    _away(data["member2"], 2)
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 0          # day 2 is only for course students
    _away(data["member2"], 3)
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 1
        assert absence.run_absence_nudges(force=True) == 0          # once per step
    assert sent[0][0] == "member2@t.dev" and "تحديات جديدة" in sent[0][2]
    assert "عضوات المنصة" in alerts[0][1]
    _away(data["member2"], 30)
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 0          # stop after three weeks


def test_no_email_when_stopped_or_mail_off(app, data, mail):
    sent, _, _ = mail
    u = _away(data["member2"], 7)
    u.profile.email_reminders = False
    db.session.commit()
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 1
    assert not sent and not AbsenceNudge.query.one().email_ok
    app.config["MAIL_SERVER"] = None
    u.profile.email_reminders = True
    _away(data["member2"], 14)
    with app.test_request_context():
        absence.run_absence_nudges(force=True)
    assert not sent


def test_stop_link_works_without_login(app, client, data):
    u = db.session.get(User, data["member"])
    with app.test_request_context():
        token = absence.stop_token(u)
    page = client.get(f"/reminders/email/stop/{token}")
    assert page.status_code == 200 and db.session.get(User, data["member"]).profile.email_reminders  # GET changes nothing
    client.post(f"/reminders/email/stop/{token}", data={"action": "stop"})
    assert db.session.get(User, data["member"]).profile.email_reminders is False
    assert client.get("/reminders/email/stop/forged-token").status_code == 404


def test_dashboard_email_toggle(app, client, data):
    login(client, "member@t.dev")
    client.post("/my-castle/telegram/settings", data={"action": "email_toggle", "next": "/my-castle"})
    assert db.session.get(User, data["member"]).profile.email_reminders is False


# ---------------- clinic ----------------

def _paid(data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active"))
    db.session.commit()


def test_clinic_needs_paid_seat(app, client, data):
    login(client, "member@t.dev")
    r = client.get("/my-castle/clinic")
    assert r.status_code == 200 and "Tower 1" in r.get_data(as_text=True)
    assert client.post("/my-castle/clinic", data={"skill": "grammar", "body": "x" * 20}).status_code == 403


def test_student_flags_problem_and_trainer_books_clinic(app, client, data, monkeypatch):
    alerts = []
    monkeypatch.setattr(team, "alert", lambda key, text: alerts.append((key, text)) or True)
    _paid(data)
    login(client, "member@t.dev")
    client.post("/my-castle/clinic", data={"skill": "pronunciation", "body": "My th sounds like z every time"})
    req = SkillRequest.query.one()
    assert req.status == "open" and req.batch_id == data["batch"]
    assert alerts and alerts[0][0] == "courses" and "النطق" in alerts[0][1]
    assert client.post("/my-castle/clinic", data={"skill": "grammar", "body": "short"}).status_code == 200
    assert SkillRequest.query.count() == 1                           # too short

    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    page = client.get("/admin/clinic").get_data(as_text=True)
    assert "My th sounds like z" in page
    start = (utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    client.post("/admin/clinic", data={"action": "schedule", "batch": data["batch"], "skill": "pronunciation",
                                       "starts_at": start, "minutes": 25, "req": [req.id]})
    sess = Session.query.filter_by(kind="clinic_pronunciation").one()
    assert sess.duration_minutes == 25 and sess.batch_id == data["batch"]
    req = db.session.get(SkillRequest, req.id)
    assert req.status == "planned" and req.session_id == sess.id
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.clinic_planned").count() == 1

    # after the session ends the problem is closed automatically
    sess.starts_at = utcnow() - timedelta(hours=1)
    db.session.commit()
    from app import clinic
    assert clinic.close_finished() == 1 and db.session.get(SkillRequest, req.id).status == "done"


def _free_month(data, days_left=20):
    u = db.session.get(User, data["member"])
    u.membership_status, u.membership_plan = "active", "free"
    u.membership_until = utcnow() + timedelta(days=days_left)
    db.session.commit()


def test_free_month_member_uses_the_clinic(app, client, data, monkeypatch):
    monkeypatch.setattr(team, "alert", lambda key, text: True)
    batch = db.session.get(Batch, data["batch"])
    batch.meeting_url = "https://meet.example/course-room"
    db.session.add(Session(batch_id=batch.id, title="Course only clinic", kind="clinic_grammar",
                           meeting_url=batch.meeting_url, starts_at=utcnow() + timedelta(days=1)))
    _free_month(data)
    login(client, "member@t.dev")
    assert "/my-castle/clinic" in client.get("/tower/1/").get_data(as_text=True)
    assert "/my-castle/clinic" in client.get("/my-castle/").get_data(as_text=True)
    client.post("/my-castle/clinic", data={"skill": "grammar", "body": "When do I use present perfect?"})
    req = SkillRequest.query.one()
    assert req.status == "open" and req.batch_id is None
    assert "Course only clinic" not in client.get("/my-castle/clinic").get_data(as_text=True)

    client.post("/auth/logout")
    login(client, "trainer2@t.dev")                                  # no batch of her own is needed to answer
    assert "When do I use present perfect?" in client.get("/admin/clinic").get_data(as_text=True)
    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    form = {"action": "schedule", "batch": batch.id, "skill": "grammar", "title": "Guests welcome", "minutes": 25,
            "starts_at": (utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"), "req": [req.id]}
    for url in ("", "https://meet.example/course-room"):             # never the course's permanent link
        client.post("/admin/clinic", data={**form, "meeting_url": url})
        assert Session.query.filter_by(title="Guests welcome").count() == 0
    client.post("/admin/clinic", data={**form, "meeting_url": "https://meet.example/clinic-1"})
    sess = Session.query.filter_by(title="Guests welcome").one()
    req = db.session.get(SkillRequest, req.id)
    assert req.status == "planned" and req.session_id == sess.id

    client.post("/auth/logout")
    login(client, "member@t.dev")
    page = client.get("/my-castle/clinic").get_data(as_text=True)
    assert "https://meet.example/clinic-1" in page
    assert "Course only clinic" not in page and "course-room" not in page


def test_any_trainer_answers_a_free_month_member(app, client, data):
    _free_month(data)
    req = SkillRequest(user_id=data["member"], skill="grammar", body="Present perfect vs past")
    db.session.add(req)
    db.session.commit()
    login(client, "trainer2@t.dev")
    client.post("/admin/clinic", data={"action": "answer", "req_id": req.id, f"note_{req.id}": "For experience."})
    assert db.session.get(SkillRequest, req.id).status == "done"


def test_clinic_closes_when_the_free_month_ends(app, client, data):
    _free_month(data, days_left=-1)
    login(client, "member@t.dev")
    assert client.post("/my-castle/clinic", data={"skill": "grammar", "body": "x" * 20}).status_code == 403
    assert "/my-castle/clinic" not in client.get("/tower/1/").get_data(as_text=True)


def test_other_trainer_cannot_see_or_answer(app, client, data):
    _paid(data)
    req = SkillRequest(user_id=data["member"], batch_id=data["batch"], skill="grammar", body="Present perfect vs past")
    db.session.add(req)
    db.session.commit()
    login(client, "trainer2@t.dev")
    assert "Present perfect vs past" not in client.get("/admin/clinic").get_data(as_text=True)
    assert client.post("/admin/clinic", data={"action": "answer", "req_id": req.id,
                                              f"note_{req.id}": "hi"}).status_code == 403
    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    client.post("/admin/clinic", data={"action": "answer", "req_id": req.id, f"note_{req.id}": "Use it for experience."})
    req = db.session.get(SkillRequest, req.id)
    assert req.status == "done" and req.trainer_note == "Use it for experience."


def test_clinic_sessions_do_not_count_as_course_lessons(app, data):
    _paid(data)
    db.session.add(Session(batch_id=data["batch"], title="Clinic", kind="clinic_grammar",
                           starts_at=utcnow() - timedelta(hours=2)))
    db.session.commit()
    stats = services.member_stats(db.session.get(User, data["member"]))
    assert stats["batches"][0]["total"] == 1
