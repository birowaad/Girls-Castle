"""'Not a robot' check on sign-up: built-in picture code (or written sum), honeypot, and Cloudflare Turnstile."""
import pytest

from app import human_check
from app.models import User

FORM = {"full_name": "Huda Test", "email": "huda@example.com", "password": "Strongpass1", "confirm": "Strongpass1",
        "country": "sudan", "preferred_language": "ar", "english_level": "A1-A2", "program_interest": 0,
        "adult": "y", "woman": "y", "guidelines": "y", "telegram_username": "huda_test"}


@pytest.fixture
def hc_on(app):
    app.config.update(HUMAN_CHECK=True)
    yield
    app.config.update(HUMAN_CHECK=False, TURNSTILE_SITE_KEY=None, TURNSTILE_SECRET_KEY=None)


def _challenge(client):
    with client.session_transaction() as s:
        return dict(s[human_check.SESSION_KEY])


def test_page_shows_code_picture_and_written_question(app, client, hc_on):
    with client.session_transaction() as s:
        s["lang"] = "ar"
    page = client.get("/auth/register").get_data(as_text=True)
    assert 'id="human_code"' in page and "/auth/human-code.svg" in page and "كم يساوي" in page
    assert "<title>" in page and "<style>" not in page.split("<title>")[1].split("</title>")[0]
    code = _challenge(client)["code"]
    svg = client.get("/auth/human-code.svg")
    assert svg.mimetype == "image/svg+xml" and svg.headers["Cache-Control"] == "no-store"
    assert all(d in svg.get_data(as_text=True) for d in code)


def test_wrong_code_refused_right_code_accepted(app, client, hc_on):
    client.get("/auth/register")
    r = client.post("/auth/register", data={**FORM, "human_code": "0000"})
    assert r.status_code == 200 and "hc-err" in r.get_data(as_text=True)
    assert User.query.filter_by(email="huda@example.com").first() is None
    code = _challenge(client)["code"]  # a fresh code after the failed try
    assert client.post("/auth/register", data={**FORM, "human_code": code}).status_code == 302
    assert User.query.filter_by(email="huda@example.com").first()


def test_written_sum_answer_and_arabic_digits_accepted(app, client, hc_on):
    client.get("/auth/register")
    ch = _challenge(client)
    answer = str(ch["a"] + ch["b"]).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    assert client.post("/auth/register", data={**FORM, "human_code": answer}).status_code == 302


def test_new_code_keeps_question(app, client, hc_on):
    client.get("/auth/register")
    before = _challenge(client)
    client.get("/auth/human-code.svg?new=1")
    after = _challenge(client)
    assert (after["a"], after["b"]) == (before["a"], before["b"])


def test_honeypot_blocks_bots(app, client, hc_on):
    client.get("/auth/register")
    code = _challenge(client)["code"]
    r = client.post("/auth/register", data={**FORM, "human_code": code, "website": "http://spam"})
    assert r.status_code == 200 and User.query.filter_by(email="huda@example.com").first() is None


def test_turnstile_used_when_keys_set(app, client, hc_on, monkeypatch):
    app.config.update(TURNSTILE_SITE_KEY="0x4site", TURNSTILE_SECRET_KEY="0x4secret")
    page = client.get("/auth/register").get_data(as_text=True)
    assert 'data-sitekey="0x4site"' in page and "0x4secret" not in page and 'id="human_code"' not in page
    seen = {}
    monkeypatch.setattr(human_check, "_verify_turnstile", lambda tok, ip: seen.setdefault("tok", tok) == "good")
    assert client.post("/auth/register", data={**FORM, "cf-turnstile-response": "bad"}).status_code == 200
    seen.clear()
    assert client.post("/auth/register", data={**FORM, "cf-turnstile-response": "good"}).status_code == 302


def test_off_switch(app, client):
    page = client.get("/auth/register").get_data(as_text=True)
    assert 'id="human_code"' not in page
    assert client.post("/auth/register", data=FORM).status_code == 302
