"""Sign in with Google: state check, linking an existing account, and new members still confirming women-only."""
from urllib.parse import urlparse, parse_qs

import pytest

from app.auth import google
from app.models import User


@pytest.fixture
def g_on(app, monkeypatch):
    app.config.update(GOOGLE_CLIENT_ID="cid.apps.googleusercontent.com", GOOGLE_CLIENT_SECRET="gsecret",
                      SITE_URL="https://castle.example")
    ident = {"sub": "g-123", "email": "newgirl@gmail.com", "name": "Amna Yousif"}
    monkeypatch.setattr(google, "fetch_identity", lambda code: dict(ident))
    yield ident
    app.config.update(GOOGLE_CLIENT_ID=None, GOOGLE_CLIENT_SECRET=None, SITE_URL=None)


def _start(client):
    r = client.get("/auth/google")
    assert r.status_code == 302
    q = parse_qs(urlparse(r.location).query)
    assert r.location.startswith("https://accounts.google.com/")
    assert q["redirect_uri"] == ["https://castle.example/auth/google/callback"] and "gsecret" not in r.location
    return q["state"][0]


def test_button_hidden_until_configured(app, client):
    assert "Continue with Google" not in client.get("/auth/login?lang=en").get_data(as_text=True)
    assert client.get("/auth/google").status_code == 404


def test_new_member_must_confirm_women_only(app, client, data, g_on):
    assert "data-google-btn" in client.get("/auth/register").get_data(as_text=True)
    state = _start(client)
    r = client.get(f"/auth/google/callback?state={state}&code=abc")
    assert r.location.endswith("/auth/google/complete")
    assert User.query.filter_by(email="newgirl@gmail.com").first() is None
    page = client.get("/auth/google/complete").get_data(as_text=True)
    assert "newgirl@gmail.com" in page and "Amna Yousif" in page
    base = {"full_name": "Amna Yousif", "country": "sudan", "preferred_language": "ar", "english_level": "A1-A2", "program_interest": 0,
            "adult": "y", "guidelines": "y", "telegram_username": "t.me/amna_y"}
    r = client.post("/auth/google/complete", data=base)          # no women-only confirmation
    assert r.status_code == 200 and User.query.filter_by(email="newgirl@gmail.com").first() is None
    r = client.post("/auth/google/complete", data={**base, "woman": "y"})
    assert r.status_code == 302
    u = User.query.filter_by(email="newgirl@gmail.com").first()
    assert u.google_sub == "g-123" and u.trial_ends_at and u.profile.country == "sudan"
    # next time Google signs her straight in
    client.post("/auth/logout")
    client.get("/auth/logout")
    state = _start(client)
    assert client.get(f"/auth/google/callback?state={state}&code=x").location.endswith("/my-castle/")


def test_existing_email_is_linked(app, client, data, g_on):
    g_on["email"] = "member@t.dev"
    state = _start(client)
    r = client.get(f"/auth/google/callback?state={state}&code=abc")
    assert "/my-castle" in r.location
    assert User.query.filter_by(email="member@t.dev").first().google_sub == "g-123"


def test_bad_state_and_cancel_are_refused(app, client, data, g_on):
    _start(client)
    r = client.get("/auth/google/callback?state=forged&code=abc")
    assert r.location.endswith("/auth/login") and User.query.filter_by(google_sub="g-123").first() is None
    state = _start(client)
    r = client.get(f"/auth/google/callback?state={state}&error=access_denied")
    assert r.location.endswith("/auth/login")
    # the state is single-use
    assert client.get(f"/auth/google/callback?state={state}&code=abc").location.endswith("/auth/login")


def test_complete_page_needs_google_first(app, client, data):
    assert client.get("/auth/google/complete").location.endswith("/auth/register")


def test_unverified_google_email_rejected(app, client, data, g_on, monkeypatch):
    def unverified(code):
        raise google.GoogleError("unverified")
    monkeypatch.setattr(google, "fetch_identity", unverified)
    state = _start(client)
    assert client.get(f"/auth/google/callback?state={state}&code=abc").location.endswith("/auth/login")
