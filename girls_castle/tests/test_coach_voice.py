"""The coach's own ears and voice on our server (app/coach/voice.py) and the open models behind her answers: who gets
them, that only her own coach messages can be spoken, and that everything falls back when a service is down."""
import io
import json
from unittest import mock

from app.coach import engine, voice
from app.coach.routes import MAX_ANSWER
from app.extensions import db
from app.models import CoachMessage, SiteSetting
from tests.conftest import login
from tests.test_voice import Fresh


def _as(app, email):
    c = Fresh(app.test_client()); login(c, email)
    return c


def _service(app, up=True, calls=None):
    """A fake voice service: answers /health, /stt and /tts."""
    app.config["COACH_VOICE_URL"] = "http://voice.test"
    voice._health.update(at=-1e9, url=None)

    def call(path, body=None, kind="", timeout=0):
        if calls is not None:
            calls.append((path, body))
        if not up:
            raise voice.VoiceError("down")
        return {"/health": b'{"ok": true}', "/stt": b'{"text": "I like tea."}', "/tts": b"MP3"}[path]
    return mock.patch.object(voice, "_call", call)


def _mode(m):
    db.session.add(SiteSetting(key=voice.MODE_KEY, value=m)); db.session.commit()


def test_without_the_service_the_page_is_as_before(app, data):
    voice._health.update(at=-1e9, url=None)
    html = _as(app, "trainer@t.dev").get("/coach/").get_data(as_text=True)
    assert "data-server-voice" not in html and "data-voice-pick" in html


def test_trial_is_for_the_team_until_the_admin_opens_it(app, data):
    with _service(app):
        assert "data-server-voice" in _as(app, "trainer@t.dev").get("/coach/").get_data(as_text=True)
        m = _as(app, "member@t.dev")
        assert "data-server-voice" not in m.get("/coach/").get_data(as_text=True)
        assert m.post("/coach/transcribe", data={"audio": (io.BytesIO(b"x"), "a.webm")}).status_code == 404
        assert m.post("/coach/message", json={"text": "Hello"}).json["voice"] == []
        a = _as(app, "admin@t.dev")
        assert 'value="staff" checked' in a.get("/admin/coach-voice").get_data(as_text=True)
        a.post("/admin/coach-voice", data={"mode": "all", "voice": "bf_emma"})
        html = m.get("/coach/").get_data(as_text=True)
        assert "data-server-voice" in html and "NVIDIA" in html          # the credit its licence asks for
        assert "v=bf_emma" in m.post("/coach/message", json={"text": "Hello again"}).json["voice"][0]["url"]
        a.post("/admin/coach-voice", data={"mode": "off", "voice": "nonsense"})
        assert voice.SPEED and SiteSetting.query.filter_by(key=voice.VOICE_KEY).one().value == "bf_emma"
        assert "data-server-voice" not in a.get("/coach/").get_data(as_text=True)
    assert _as(app, "member@t.dev").get("/admin/coach-voice").status_code in (302, 403)


def test_speaks_only_her_own_coach_messages(app, data):
    _mode("all")
    calls = []
    with _service(app, calls=calls):
        m = _as(app, "member@t.dev")
        d = m.post("/coach/message", json={"text": "I am fine"}).json
        r = m.get(d["voice"][0]["url"])
        assert r.status_code == 200 and r.mimetype == "audio/mpeg" and r.data == b"MP3"
        assert json.loads(calls[-1][1])["text"] == d["voice"][0]["text"]
        assert _as(app, "member2@t.dev").get(d["voice"][0]["url"]).status_code == 404
        hers = CoachMessage.query.filter_by(role="member").first().id
        assert m.get(f"/coach/speech/{hers}/0.mp3").status_code == 404
        coach = CoachMessage.query.filter_by(role="coach").first().id
        assert m.get(f"/coach/speech/{coach}/99.mp3").status_code == 404


def test_transcribe_and_service_down(app, data):
    _mode("all")
    m = _as(app, "member@t.dev")
    with _service(app):
        r = m.post("/coach/transcribe", data={"audio": (io.BytesIO(b"sound"), "a.webm")})
        assert r.json == {"text": "I like tea."}
        assert m.post("/coach/transcribe", data={}).status_code == 400
    with _service(app, up=False):
        assert m.post("/coach/transcribe", data={"audio": (io.BytesIO(b"sound"), "a.webm")}).status_code == 503
        assert "data-server-voice" not in m.get("/coach/").get_data(as_text=True)
        d = m.post("/coach/message", json={"text": "Hello"}).json
        assert d["reply"] and d["voice"] == []


def test_sentences_for_the_voice():
    s = voice.sentences
    assert s("Oh, nice! You like tea in the morning. What do you eat? (ماذا تأكلين؟)") == \
        ["Oh, nice! You like tea in the morning.", "What do you eat?"]
    assert s("**Great** 😊") == ["Great"] and s("ماذا تأكلين؟") == [] and s("") == []


def _answers(**by_host):
    seen = []

    def urlopen(req, timeout=0):
        host = "cloudflare" if "cloudflare" in req.full_url else "openrouter"
        seen.append((host, json.loads(req.data)))
        out = by_host[host]
        if isinstance(out, Exception):
            raise out
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = json.dumps({"choices": [{"message": {"content": out}}]}).encode()
        return resp
    return seen, mock.patch("urllib.request.urlopen", urlopen)


def _keys(app):
    app.config.update(CLOUDFLARE_ACCOUNT_ID="acc", CLOUDFLARE_AI_TOKEN="tok", OPENROUTER_API_KEY="or", ANTHROPIC_API_KEY="paid",
                      COACH_MODEL="google/gemma-4-31b-it:free", COACH_PROVIDER="auto")


def test_open_models_in_order(app, data):
    _keys(app)
    assert [p for p, _ in engine.providers()] == ["cloudflare", "openrouter"]        # the paid key never answers by itself
    seen, patch = _answers(cloudflare='{"reply": "Hello! How are you?", "tip": ""}')
    with patch:
        assert engine.reply("B1-B2", "Tea", [], [], "Hi")[0] == "Hello! How are you?"
    assert seen[0][1]["model"] == "@cf/google/gemma-4-26b-a4b-it"
    app.config["COACH_PROVIDER"] = "openrouter"
    assert [p for p, _ in engine.providers()] == ["openrouter"]


def test_daily_allowance_used_up_goes_to_the_next_model(app, data):
    _keys(app)
    seen, patch = _answers(cloudflare=OSError("429"), openrouter="<think>hm</think>Nice. What do you cook?")
    with patch:
        answer, _, ai = engine.reply("B1-B2", "Food", [], [], "I cook")
    assert ai and answer == "Nice. What do you cook?"
    assert [h for h, _ in seen] == ["cloudflare", "openrouter"] and seen[1][1]["model"] == "google/gemma-4-31b-it:free"


def test_a_long_answer_is_kept_whole(app, data):
    """One tap, she speaks as long as she needs: about three minutes of words fit in the box and in the message."""
    m = _as(app, "member@t.dev")
    html = m.get("/coach/").get_data(as_text=True)
    assert f'maxlength="{MAX_ANSWER}"' in html
    text = ("I like tea. " * 200).strip()[:MAX_ANSWER].strip()
    assert m.post("/coach/message", json={"text": text, "spoken": True}).status_code == 200
    assert CoachMessage.query.filter_by(role="member").one().body == text
