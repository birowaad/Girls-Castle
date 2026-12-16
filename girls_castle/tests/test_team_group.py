"""Team Telegram group: the bot remembers the group, staff create the topics once, alerts go to the right topic."""
import pytest

from app.extensions import db
from app.models import TeamGroup, TeamTopic
from app.telegram import bot
from app.telegram.team_topics import TOPICS
from tests.conftest import login, make



@pytest.fixture()
def tg(app, monkeypatch):
    app.config.update(TELEGRAM_BOT_TOKEN="123:ABC", TELEGRAM_BOT_USERNAME="GirlsCastleBot",
                      SITE_URL="https://castle.example", TEAM_ALERTS_SYNC=True)
    sent = []
    counter = {"n": 100}

    def fake(method, payload, timeout=8):
        sent.append((method, payload))
        counter["n"] += 1
        if method == "createForumTopic":
            return {"ok": True, "result": {"message_thread_id": counter["n"]}}
        if method == "sendMessage":
            return {"ok": True, "result": {"message_id": counter["n"]}}
        return {"ok": True, "result": True}
    monkeypatch.setattr(bot, "call", fake)
    return sent


def _group_message(client, chat_id=-1001, is_forum=True, title="فريق القلعة"):
    return client.post("/telegram/webhook",
                       json={"message": {"chat": {"id": chat_id, "type": "supergroup", "title": title, "is_forum": is_forum},
                                         "text": "hi"}},
                       headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()})


def test_webhook_remembers_group_without_replying(app, client, tg):
    assert _group_message(client).status_code == 200
    g = TeamGroup.query.one()
    assert g.chat_id == "-1001" and g.is_forum and g.title == "فريق القلعة"
    assert tg == []   # never talks in the group on its own


def test_create_topics_once_and_pin(app, client, data, tg):
    _group_message(client)
    g = TeamGroup.query.one()
    login(client, "admin@t.dev")
    assert client.get("/admin/team-group").status_code == 200
    client.post("/admin/team-group", data={"action": "select", "group_id": g.id})
    assert db.session.get(TeamGroup, g.id).selected
    client.post("/admin/team-group", data={"action": "create"})
    methods = [m for m, _ in tg]
    assert methods.count("createForumTopic") == len(TOPICS) - 1
    assert methods.count("editGeneralForumTopic") == 1
    assert methods.count("pinChatMessage") == len(TOPICS)
    assert methods.count("closeForumTopic") == 1
    assert TeamTopic.query.count() == len(TOPICS)
    # pressing again creates nothing new
    tg.clear()
    client.post("/admin/team-group", data={"action": "create"})
    assert tg == []


def test_create_stops_on_telegram_error_and_resumes(app, client, data, tg, monkeypatch):
    _group_message(client)
    g = TeamGroup.query.one()
    login(client, "admin@t.dev")
    client.post("/admin/team-group", data={"action": "select", "group_id": g.id})
    real = bot.call
    calls = {"n": 0}

    def flaky(method, payload, timeout=8):
        if method == "createForumTopic":
            calls["n"] += 1
            if calls["n"] == 3:
                return {"ok": False, "description": "Bad Request: not enough rights to create a topic"}
        return real(method, payload, timeout)
    monkeypatch.setattr(bot, "call", flaky)
    r = client.post("/admin/team-group", data={"action": "create"}, follow_redirects=True)
    assert "not enough rights" in r.get_data(as_text=True)
    assert TeamTopic.query.count() == 3   # general + 2 created
    client.post("/admin/team-group", data={"action": "create"})
    assert TeamTopic.query.count() == len(TOPICS)


def test_alerts_go_to_matching_topic_without_email(app, client, data, tg):
    _group_message(client)
    g = TeamGroup.query.one()
    login(client, "admin@t.dev")
    client.post("/admin/team-group", data={"action": "select", "group_id": g.id})
    client.post("/admin/team-group", data={"action": "create"})
    courses = TeamTopic.query.filter_by(key="courses").one()
    client.get("/auth/logout")
    login(client, "member@t.dev")
    tg.clear()
    client.post(f"/programs/batch/{data['batch2']}/enroll")
    alerts = [p for m, p in tg if m == "sendMessage"]
    assert len(alerts) == 1 and alerts[0]["message_thread_id"] == courses.thread_id
    assert "member@t.dev" not in alerts[0]["text"] and "نادي المناظرة" in alerts[0]["text"]


def test_signup_alert_has_no_email(app, client, tg):
    from app.auth.routes import _team_signup_alert
    from app.extensions import db as _db
    with app.test_request_context():
        _db.session.add(TeamGroup(chat_id="-9", title="t", is_forum=True, selected=True))
        _db.session.add(TeamTopic(chat_id="-9", key="marketing", thread_id=7))
        u = make("huda@t.dev", "member", "Huda Test")
        u.profile.country = "SD"
        _db.session.commit()
        _team_signup_alert(u)
    payload = tg[-1][1]
    assert payload["message_thread_id"] == 7 and "Huda" in payload["text"] and "huda@t.dev" not in payload["text"]


def test_alert_off_or_unconfigured_does_nothing(app, tg):
    from app.telegram import team
    with app.test_request_context():
        assert team.alert("marketing", "x") is False
        g = TeamGroup(chat_id="-1", title="t", is_forum=True, selected=True, notify=False)
        db.session.add(g)
        db.session.add(TeamTopic(chat_id="-1", key="marketing", thread_id=5))
        db.session.commit()
        assert team.alert("marketing", "x") is False
        g.notify = True
        db.session.commit()
        assert team.alert("marketing", "x") is True
    assert tg[-1][1]["message_thread_id"] == 5


def test_members_cannot_open_team_page(app, client, data, tg):
    login(client, "member@t.dev")
    assert client.get("/admin/team-group").status_code in (302, 403)
