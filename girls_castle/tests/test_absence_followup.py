"""Absence follow-up: required Telegram handle, warm ladder messages, team digest, replies, admin page."""
from datetime import date, timedelta

import pytest
from flask import g

from app.extensions import db
from app.forms import clean_telegram
from app.models import AbsenceNudge, Batch, Enrollment, User
from app.models.base import utcnow
from app.telegram import absence, bot, team
from tests.conftest import login

SECRET = {}


@pytest.fixture
def tg(app, monkeypatch):
    app.config.update(TELEGRAM_BOT_TOKEN="123:ABC", TELEGRAM_BOT_USERNAME="GirlsCastleBot", SITE_URL="https://castle.example")
    sent, alerts = [], []
    monkeypatch.setattr(bot, "call", lambda method, payload, timeout=8: sent.append((method, payload)) or {"ok": True})
    monkeypatch.setattr(team, "alert", lambda key, text: alerts.append((key, text)) or True)
    return sent, alerts


def _student(data, days_away, linked=True, lang="ar"):
    b = db.session.get(Batch, data["batch"])
    b.start_date, b.status = date.today() - timedelta(days=40), "running"
    u = db.session.get(User, data["member"])
    u.preferred_language = lang
    db.session.add(Enrollment(user_id=u.id, batch_id=b.id, status="active"))
    seen = utcnow() - timedelta(days=days_away)
    u.last_seen_at = u.last_login_at = u.created_at = seen
    u.profile.telegram_username = "sara_member"
    u.profile.telegram_chat_id = "777" if linked else None
    db.session.commit()
    return u


def _texts(sent):
    return [p["text"] for m, p in sent if m == "sendMessage"]


def test_clean_telegram():
    assert clean_telegram("@Sara_99") == "Sara_99"
    assert clean_telegram("https://t.me/Sara_Ali") == "Sara_Ali"
    assert clean_telegram("+249 912 345 678") == "+249912345678"
    assert clean_telegram("00249912345678") == "+249912345678"
    assert clean_telegram("sara ali") is None and clean_telegram("abc") is None


def test_profile_requires_telegram_for_students(app, client, data):
    login(client, "member@t.dev")
    base = {"full_name": "Sara Member", "country": "sudan", "preferred_language": "en", "weekly_goal_minutes": 60}
    r = client.post("/auth/profile", data=base)
    assert r.status_code == 200 and b"Please add your Telegram username" in r.data
    r = client.post("/auth/profile", data=dict(base, telegram_username="not valid"))
    assert b"at least 5 letters" in r.data
    client.post("/auth/profile", data=dict(base, telegram_username="@Sara_Member"))
    assert db.session.get(User, data["member"]).profile.telegram_username == "Sara_Member"


def test_trainer_profile_does_not_require_telegram(app, client, data):
    login(client, "trainer@t.dev")
    r = client.post("/auth/profile", data={"full_name": "Trainer", "country": "sudan", "preferred_language": "en",
                                           "weekly_goal_minutes": 60})
    assert r.status_code == 302


def test_dashboard_asks_for_handle(app, client, data):
    login(client, "member@t.dev")
    assert "Add your Telegram username" in client.get("/my-castle").get_data(as_text=True) \
        or "Add your Telegram username" in client.get("/my-castle/").get_data(as_text=True)


def test_opening_a_page_counts_as_present(app, client, data):
    u = db.session.get(User, data["member"])
    u.last_seen_at = utcnow() - timedelta(days=5)
    db.session.commit()
    login(client, "member@t.dev")
    client.get("/")
    assert db.session.get(User, data["member"]).last_seen_at > utcnow() - timedelta(minutes=1)


def test_ladder_sends_once_per_step_and_digest(app, data, tg):
    sent, alerts = tg
    _student(data, 2)
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 1
        assert absence.run_absence_nudges(force=True) == 0        # never twice
    texts = _texts(sent)
    assert len(texts) == 1 and "افتقدناكي" in texts[0] and "Sara" in texts[0]
    assert alerts and alerts[0][0] == "courses" and "Sara Member" in alerts[0][1] and "@sara_member" in alerts[0][1]
    row = AbsenceNudge.query.one()
    assert row.step == 2 and row.telegram_ok


def test_ladder_steps_and_stop(app, data, tg):
    sent, _ = tg
    u = _student(data, 3)
    with app.test_request_context():
        absence.run_absence_nudges(force=True)
        assert "اشتقنا لصوتك" in _texts(sent)[-1]
        # a week away: only the week message, even though day 2 was never sent
        u.last_seen_at = u.last_login_at = u.created_at = utcnow() - timedelta(days=8)
        db.session.commit()
        absence.run_absence_nudges(force=True)
        assert "أسبوع كامل" in _texts(sent)[-1]
        n = len(sent)
        u.last_seen_at = u.last_login_at = u.created_at = utcnow() - timedelta(days=25)
        db.session.commit()
        assert absence.run_absence_nudges(force=True) == 0 and len(sent) == n   # stop after three weeks


def test_unlinked_student_is_in_digest_only(app, data, tg):
    sent, alerts = tg
    _student(data, 4, linked=False)
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 1
    assert not _texts(sent) and "تواصلي معها بالخاص" in alerts[0][1]


def test_english_and_send_window(app, data, tg):
    sent, _ = tg
    u = _student(data, 2, lang="en")
    noon_riyadh = utcnow().replace(hour=9, minute=0)          # 12:00 in Riyadh: outside the evening window
    evening = noon_riyadh.replace(hour=16)                    # 19:00 in Riyadh
    u.last_seen_at = u.last_login_at = u.created_at = evening - timedelta(days=2)
    db.session.commit()
    with app.test_request_context():
        assert absence.run_absence_nudges(now=noon_riyadh) == 0
        assert absence.run_absence_nudges(now=evening) == 1
    assert "We missed you" in _texts(sent)[0]


def test_reply_stops_ladder_and_reaches_team(app, client, data, tg):
    sent, alerts = tg
    u = _student(data, 3)
    r = client.post("/telegram/webhook", json={"message": {"chat": {"id": 777, "type": "private"}, "text": "النت قاطع عندنا"}},
                    headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})
    assert r.status_code == 200
    assert alerts and "النت قاطع عندنا" in alerts[-1][1] and "Sara Member" in alerts[-1][1]
    assert "وصلت رسالتك" in _texts(sent)[-1]
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 0


def test_welcome_back(app, data, tg):
    sent, _ = tg
    u = _student(data, 3)
    with app.test_request_context():
        absence.run_absence_nudges(force=True)
        assert absence.welcome_back() == 0             # still away
        u.last_seen_at = utcnow()
        db.session.commit()
        assert absence.welcome_back() == 1
        assert absence.welcome_back() == 0             # once
    assert "رجعتي" in _texts(sent)[-1]


def test_follow_up_page(app, client, data, tg):
    _student(data, 9)
    login(client, "admin@t.dev")
    html = client.get("/admin/follow-up").get_data(as_text=True)
    assert "Sara Member" in html and "@sara_member" in html
    g.pop("_login_user", None)   # the test app context is shared between requests
    client = app.test_client()
    login(client, "trainer@t.dev")            # her batch's trainer sees her too
    assert "Sara Member" in client.get("/admin/follow-up").get_data(as_text=True)
    g.pop("_login_user", None)   # the test app context is shared between requests
    client = app.test_client()
    login(client, "trainer2@t.dev")           # another trainer does not
    assert "Sara Member" not in client.get("/admin/follow-up").get_data(as_text=True)
    g.pop("_login_user", None)   # the test app context is shared between requests
    client = app.test_client()
    login(client, "member2@t.dev")
    assert client.get("/admin/follow-up").status_code in (302, 403)



def test_when_telegram_is_down_the_absence_message_is_sent_later(app, data, tg, monkeypatch):
    sent, alerts = tg
    _student(data, 2)
    works = bot.call

    def down(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(bot, "call", down)
    monkeypatch.setattr(bot.time, "sleep", lambda s: None)
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 0 and alerts == [] and AbsenceNudge.query.count() == 0
        monkeypatch.setattr(bot, "call", works)
        assert absence.run_absence_nudges(force=True) == 1
    assert "افتقدناكي" in _texts(sent)[0]


def test_no_absence_message_before_two_days_of_the_batch(app, data, tg):
    """Away for long, but the batch started yesterday: her absence is counted from the first day of the batch."""
    _student(data, 9)
    b = db.session.get(Batch, data["batch"])
    today = absence.local_now().date()
    b.start_date = today - timedelta(days=1)
    db.session.commit()
    with app.test_request_context():
        assert absence.run_absence_nudges(force=True) == 0
        b.start_date = today - timedelta(days=2)
        db.session.commit()
        assert absence.run_absence_nudges(force=True) == 1
