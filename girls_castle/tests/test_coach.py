import json
from datetime import date
from unittest import mock

from app.extensions import db
from app.models import CoachMessage, ProgressRecord, Enrollment, DailyChallenge
from tests.conftest import login


def _enroll(data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()


def test_coach_requires_enrollment(app, client, data):
    login(client, "member2@t.dev")
    assert client.get("/courses/speaking-course/coach").status_code == 302
    assert client.post("/courses/speaking-course/coach/message", json={"text": "hi"}).status_code == 403


def test_coach_basic_mode_and_completion(app, client, data):
    _enroll(data)
    login(client, "member@t.dev")
    assert client.get("/courses/speaking-course/coach").status_code == 200
    answers = ["i wake up at six", "Then I drink coffee because it helps me feel awake and ready for the day.",
               "After that I take my children to school and I go to work by bus with my sister every morning."]
    last = None
    for a in answers:
        last = client.post("/courses/speaking-course/coach/message", json={"text": a, "spoken": True}).json
        assert last["reply"]
    assert last["done"] and last["just_done"] and last["streak"] == 1
    assert CoachMessage.query.filter_by(role="member").count() == 3
    assert ProgressRecord.query.filter(ProgressRecord.note.like("Daily challenge %")).count() == 1
    first_tip = CoachMessage.query.filter_by(role="coach").order_by(CoachMessage.id).first().tip
    assert first_tip is None  # fallback mode stores no grammar correction tip


def test_coach_uses_ai_when_key_set(app, client, data):
    _enroll(data)
    app.config["OPENROUTER_API_KEY"] = "test-key"
    login(client, "member@t.dev")
    fake = mock.MagicMock()
    fake.__enter__.return_value.read.return_value = json.dumps(
        {"choices": [{"message": {"content": '{"reply": "Lovely! What do you eat?", "tip": "Say \\"I usually wake up\\"."}'}}]}).encode()
    with mock.patch("urllib.request.urlopen", return_value=fake) as call:
        d = client.post("/courses/speaking-course/coach/message", json={"text": "I wake up early."}).json
    assert d["ai"] and d["reply"] == "Lovely! What do you eat?" and "usually" in d["tip"]
    sent = json.loads(call.call_args[0][0].data)
    assert sent["model"] and "B1-B2" in sent["messages"][0]["content"]


def test_coach_api_error_returns_error_message(app, client, data):
    _enroll(data)
    app.config["OPENROUTER_API_KEY"] = "test-key"
    login(client, "member@t.dev")
    with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
        d = client.post("/courses/speaking-course/coach/message", json={"text": "Hello coach"}).json
    assert d["reply"] and d["ai"] is False
    assert "trouble connecting" in d["reply"].lower()


def test_coach_http_error_with_status_code(app, client, data):
    _enroll(data)
    app.config["OPENROUTER_API_KEY"] = "test-key"
    login(client, "member@t.dev")
    from urllib.error import HTTPError
    import io
    error = HTTPError(
        "https://openrouter.ai/api/v1/chat/completions",
        401,
        "Unauthorized",
        {},
        io.BytesIO(b'{"error": {"message": "Invalid API key"}}'),
    )
    with mock.patch("urllib.request.urlopen", side_effect=error):
        d = client.post("/courses/speaking-course/coach/message", json={"text": "Hello coach"}).json
    assert d["reply"] and d["ai"] is False
    assert "trouble connecting" in d["reply"].lower()


def test_coach_rejects_message_after_challenge_done(app, client, data):
    _enroll(data)
    login(client, "member@t.dev")
    answers = ["i wake up at six", "Then I drink coffee", "After that I go to work"]
    last = None
    for a in answers:
        last = client.post("/courses/speaking-course/coach/message", json={"text": a, "spoken": True}).json
    assert last["done"] is True
    # Try a 4th message - should be rejected, challenge already done
    d4 = client.post("/courses/speaking-course/coach/message", json={"text": "A fourth answer"}).json
    assert d4["done"] is True
    assert d4["just_done"] is False
    # No new member message should have been saved
    assert CoachMessage.query.filter_by(role="member").count() == 3


def test_coach_short_answers_complete_after_3_turns(app, client, data):
    _enroll(data)
    login(client, "member@t.dev")
    answers = ["yes", "no", "ok"]
    last = None
    for a in answers:
        last = client.post("/courses/speaking-course/coach/message", json={"text": a, "spoken": True}).json
    assert last["done"] is True
    assert last["just_done"] is True


def test_coach_conversation_history_sent(app, client, data):
    _enroll(data)
    app.config["OPENROUTER_API_KEY"] = "test-key"
    login(client, "member@t.dev")
    fake = mock.MagicMock()
    fake.__enter__.return_value.read.return_value = json.dumps(
        {"choices": [{"message": {"content": '{"reply": "That sounds busy. What time do you usually wake up?", "tip": ""}'}}]}).encode()
    with mock.patch("urllib.request.urlopen", return_value=fake) as call:
        # First message
        d1 = client.post("/courses/speaking-course/coach/message", json={"text": "I wake up at six."}).json
        assert d1["ai"]
        # Second message - history should include the first exchange
        d2 = client.post("/courses/speaking-course/coach/message", json={"text": "Then I drink coffee."}).json
        assert d2["ai"]
    # Verify the second call included conversation history
    sent = json.loads(call.call_args[0][0].data)
    messages = sent["messages"]
    # Should contain system + user/assistant turns from history
    assert any("wake up at six" in m.get("content", "") for m in messages)
    assert any("drink coffee" in m.get("content", "") for m in messages)


def test_admin_sets_daily_challenge(app, client, data):
    _enroll(data)
    login(client, "trainer@t.dev")
    client.post(f"/admin/programs/{data['program']}/content", data={
        "action": "challenge", "day": date.today().isoformat(), "prompt_en": "Talk about your best friend",
        "prompt_ar": "تحدّثي عن صديقتك", "questions": "How did you meet?"})
    assert DailyChallenge.query.count() == 1
    client.post("/auth/logout"); login(client, "member@t.dev")
    assert "Talk about your best friend" in client.get("/courses/speaking-course/coach").get_data(as_text=True)
