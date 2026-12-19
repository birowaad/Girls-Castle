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


def test_free_practice_has_no_reply_limit(app, client, data):
    """Free practice: after today's 3 answers she can keep talking; nothing is rejected or hidden."""
    _enroll(data)
    login(client, "member@t.dev")
    for i in range(45):     # more than the old limit of 40 a day
        d = client.post("/courses/speaking-course/coach/message", json={"text": f"Answer number {i} about my day"}).json
        assert d["reply"]
    assert CoachMessage.query.filter_by(role="member").count() == 45
    assert ProgressRecord.query.filter(ProgressRecord.note.like("Daily challenge %")).count() == 1
    html = client.get("/courses/speaking-course/coach").get_data(as_text=True)
    assert 'data-form' in html and 'data-form style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap" hidden' not in html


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


def test_coach_new_challenge_starts_empty(app, client, data):
    """A new challenge starts with an empty conversation — no previous answers loaded."""
    _enroll(data)
    login(client, "member@t.dev")
    r = client.get("/courses/speaking-course/coach")
    html = r.get_data(as_text=True)
    # Only the coach's hello message should be present; no member answers
    assert "i wake up" not in html.lower()
    assert "drink coffee" not in html.lower()
    assert r.status_code == 200


def test_coach_previous_answers_not_in_new_challenge(app, client, data):
    """Answers from yesterday's challenge must not appear in today's fresh challenge."""
    _enroll(data)
    login(client, "member@t.dev")

    # Complete today's challenge with 3 answers
    answers = ["i wake up at six", "Then I drink coffee", "After that I go to work"]
    for a in answers:
        client.post("/courses/speaking-course/coach/message", json={"text": a, "spoken": True})

    # Verify completion is recorded
    today = date.today().isoformat()
    assert ProgressRecord.query.filter_by(user_id=data["member"], note=f"Daily challenge {today}").count() == 1

    # Mock the date to tomorrow and reload the page — should be a fresh challenge
    from datetime import datetime, timedelta
    import app.coach.routes as routes_mod
    tomorrow = datetime.now() + timedelta(days=1)
    with mock.patch.object(routes_mod, "datetime") as mock_dt:
        mock_dt.now.return_value = tomorrow
        mock_dt.date = date
        r = client.get("/courses/speaking-course/coach")
        html = r.get_data(as_text=True)
        # Yesterday's answers must not appear
        assert "i wake up at six" not in html
        assert "drink coffee" not in html
        assert "go to work" not in html
        # Fresh challenge should show coach's hello
        assert "Coach Castle" in html


def test_coach_completion_survives_refresh(app, client, data):
    """Completion status persists — page refresh after completion still shows done."""
    _enroll(data)
    login(client, "member@t.dev")
    answers = ["i wake up at six", "Then I drink coffee", "After that I go to work"]
    for a in answers:
        d = client.post("/courses/speaking-course/coach/message", json={"text": a, "spoken": True}).json
    assert d["done"] is True

    # Refresh the page (GET) — should still show completion state
    r = client.get("/courses/speaking-course/coach")
    html = r.get_data(as_text=True)
    assert ("a new challenge comes tomorrow" in html or "وغدًا تحدٍّ جديد" in html)
    assert 'data-done class="flash flash-success" style="margin:10px 0 0" hidden' not in html


def test_coach_next_day_new_challenge_available(app, client, data):
    """A new challenge becomes available on the next calendar day."""
    _enroll(data)
    login(client, "member@t.dev")

    # Complete today's challenge
    answers = ["i wake up at six", "Then I drink coffee", "After that I go to work"]
    for a in answers:
        client.post("/courses/speaking-course/coach/message", json={"text": a, "spoken": True})

    # Mock tomorrow and verify a fresh challenge is available
    import app.coach.routes as routes_mod
    from datetime import datetime
    tomorrow = datetime.now() + __import__("datetime").timedelta(days=1)
    with mock.patch.object(routes_mod, "datetime") as mock_dt:
        mock_dt.now.return_value = tomorrow
        mock_dt.date = date
        # Page should show fresh challenge (not done)
        r = client.get("/courses/speaking-course/coach")
        html = r.get_data(as_text=True)
        assert 'data-done class="flash flash-success" style="margin:10px 0 0" hidden' in html
        # Submitting an answer should work (new challenge)
        d = client.post("/courses/speaking-course/coach/message", json={"text": "A fresh start tomorrow"}).json
        assert d["done"] is False  # Only 1 answer so far, not done yet


def test_coach_duplicate_submission_not_counted(app, client, data):
    """Duplicate submissions (same text) do not increase the answer count."""
    _enroll(data)
    login(client, "member@t.dev")

    # Submit first answer
    d1 = client.post("/courses/speaking-course/coach/message", json={"text": "I wake up early."}).json
    assert d1["turns"] == 1
    assert d1["done"] is False

    # Submit the same text again (duplicate) — should not count
    d2 = client.post("/courses/speaking-course/coach/message", json={"text": "I wake up early."}).json
    assert d2["turns"] == 1  # Still 1 turn — duplicate ignored
    assert d2["done"] is False

    # Submit two different answers to complete
    d3 = client.post("/courses/speaking-course/coach/message", json={"text": "Then I drink coffee."}).json
    assert d3["turns"] == 2
    d4 = client.post("/courses/speaking-course/coach/message", json={"text": "After that I go to work."}).json
    assert d4["turns"] == 3
    assert d4["done"] is True

    # Total member messages should be 3, not 4
    assert CoachMessage.query.filter_by(role="member").count() == 3


def test_model_names_are_normalised(app):
    from app.coach.engine import openrouter_model, anthropic_model
    assert openrouter_model("claude-haiku-5-5") == "anthropic/claude-haiku-5.5"
    assert openrouter_model("anthropic/claude-haiku-5.5") == "anthropic/claude-haiku-5.5"
    assert openrouter_model("") == "openrouter/free"
    assert anthropic_model("anthropic/claude-haiku-5.5") == "claude-haiku-5-5"


def test_openrouter_request_has_fallback_and_low_effort(app, client, data):
    _enroll(data)
    app.config.update(OPENROUTER_API_KEY="k", COACH_MODEL="claude-haiku-5-5")
    login(client, "member@t.dev")
    fake = mock.MagicMock()
    fake.__enter__.return_value.read.return_value = json.dumps({"choices": [{"message": {"content": '{"reply": "Nice!", "tip": ""}'}}]}).encode()
    with mock.patch("urllib.request.urlopen", return_value=fake) as call:
        client.post("/courses/speaking-course/coach/message", json={"text": "Hello"})
    sent = json.loads(call.call_args[0][0].data)
    assert sent["model"] == "anthropic/claude-haiku-5.5" and sent["models"] == ["anthropic/claude-haiku-5.5", "openrouter/free"]
    assert sent["reasoning"] == {"effort": "low"}


def test_direct_anthropic_key_is_used_without_openrouter(app, client, data):
    _enroll(data)
    app.config.update(OPENROUTER_API_KEY=None, ANTHROPIC_API_KEY="a", COACH_MODEL="anthropic/claude-haiku-5.5")
    login(client, "member@t.dev")
    fake = mock.MagicMock()
    fake.__enter__.return_value.read.return_value = json.dumps({"content": [{"type": "text", "text": '{"reply": "Hi there!", "tip": ""}'}]}).encode()
    with mock.patch("urllib.request.urlopen", return_value=fake) as call:
        d = client.post("/courses/speaking-course/coach/message", json={"text": "Hello"}).json
    assert d["ai"] and d["reply"] == "Hi there!"
    req = call.call_args[0][0]
    assert req.full_url.startswith("https://api.anthropic.com/") and json.loads(req.data)["model"] == "claude-haiku-5-5"
