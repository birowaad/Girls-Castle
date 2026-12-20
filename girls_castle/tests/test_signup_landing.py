"""A new member is never dropped inside a closed tower after signing up or signing in (Abeer 2026-12-20).
While only Tower 1 is open, links such as /auth/register?next=/tower/2/ (on the Tower 2 intro page) send her to her
own page instead: the founding share link while the offer is open, otherwise her dashboard."""
from datetime import timedelta

from app.auth import google
from app.extensions import db
from app.models.base import utcnow
from app.towers import save_open_towers, tower_of_path
from tests.conftest import login

FORM = {"password": "Password123", "confirm": "Password123", "country": "sudan", "english_level": "A1-A2",
        "program_interest": 0, "preferred_language": "ar", "guidelines": "y", "woman": "y", "adult": "y",
        "telegram_username": "+249912345678"}


def _signup(client, nxt, email="amna@t.dev"):
    client.get(f"/auth/register?next={nxt}")
    r = client.post("/auth/register", data={**FORM, "full_name": "Amna Ali", "email": email})
    assert r.status_code == 302, r.get_data(as_text=True)[:300]
    return r.headers["Location"]


def test_paths_map_to_towers(app):
    with app.test_request_context():
        assert tower_of_path("/tower/2/") == 2 and tower_of_path("/tower/2") == 2
        assert tower_of_path("/learning/#challenges") == 2 and tower_of_path("/placement/") == 2
        assert tower_of_path("/community/") == 3 and tower_of_path("/tower/4/") == 4
        assert tower_of_path("/tower/1/") == 1 and tower_of_path("/my-castle/") == 0
        assert tower_of_path("https://evil.example/tower/2/") == 0 and tower_of_path("/nope/") == 0


def test_signup_from_closed_tower_lands_on_her_page(app, client, data):
    app.config["FOUNDING_UNTIL"] = "off"
    for i, nxt in enumerate(("/tower/2/", "/learning/%23challenges", "/placement/", "/tower/3/", "/community/")):
        client.post("/auth/logout")
        loc = _signup(client, nxt, f"new{i}@t.dev")
        assert loc.endswith("/my-castle/"), (nxt, loc)


def test_signup_lands_on_founding_share_link_while_offer_open(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    loc = _signup(client, "/tower/2/")
    assert "/my-castle/founding" in loc and "welcome=1" in loc


def test_open_tower_next_is_kept(app, client, data):
    app.config["FOUNDING_UNTIL"] = "off"
    assert _signup(client, "/tower/1/").endswith("/tower/1/")
    client.post("/auth/logout")
    save_open_towers((1, 2))
    db.session.commit()
    assert _signup(client, "/tower/2/", "hiba@t.dev").endswith("/tower/2/")


def test_login_next_into_closed_tower_goes_to_dashboard(app, client, data):
    r = client.post("/auth/login?next=/tower/2/", data={"email": "member@t.dev", "password": "Password123"})
    assert r.headers["Location"].endswith("/my-castle/")
    client.post("/auth/logout")
    r = client.post("/auth/login?next=/events/", data={"email": "member@t.dev", "password": "Password123"})
    assert r.headers["Location"].endswith("/events/")
    client.post("/auth/logout")
    r = client.post("/auth/login?next=/tower/2/", data={"email": "admin@t.dev", "password": "Password123"})
    assert r.headers["Location"].endswith("/tower/2/")          # the team prepares closed towers


def test_member_opening_closed_tower_goes_home(app, client, data):
    login(client, "member@t.dev")
    r = client.get("/tower/2/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/my-castle/")
    assert client.get("/tower/1/").status_code == 200
    save_open_towers((1, 2))
    db.session.commit()
    assert client.get("/tower/2/").headers["Location"].endswith("/learning/")


def test_google_signin_next_into_closed_tower(app, client, data, monkeypatch):
    app.config.update(GOOGLE_CLIENT_ID="cid.apps.googleusercontent.com", GOOGLE_CLIENT_SECRET="s", SITE_URL="https://c.example")
    monkeypatch.setattr(google, "fetch_identity", lambda code: {"sub": "g-1", "email": "member@t.dev", "name": "Sara"})
    from urllib.parse import urlparse, parse_qs
    state = parse_qs(urlparse(client.get("/auth/google?next=/tower/2/").location).query)["state"][0]
    assert client.get(f"/auth/google/callback?state={state}&code=x").location.endswith("/my-castle/")
    app.config.update(GOOGLE_CLIENT_ID=None, GOOGLE_CLIENT_SECRET=None, SITE_URL=None)


def test_google_new_member_from_closed_tower(app, client, data, monkeypatch):
    app.config.update(GOOGLE_CLIENT_ID="cid.apps.googleusercontent.com", GOOGLE_CLIENT_SECRET="s", SITE_URL="https://c.example",
                      FOUNDING_UNTIL="off")
    monkeypatch.setattr(google, "fetch_identity", lambda code: {"sub": "g-2", "email": "newgirl@gmail.com", "name": "Amna"})
    from urllib.parse import urlparse, parse_qs
    client.get("/auth/register?next=/tower/2/")
    state = parse_qs(urlparse(client.get("/auth/google").location).query)["state"][0]
    assert client.get(f"/auth/google/callback?state={state}&code=x").location.endswith("/auth/google/complete")
    r = client.post("/auth/google/complete", data={"full_name": "Amna", "country": "sudan", "preferred_language": "ar",
                    "english_level": "A1-A2", "program_interest": 0, "adult": "y", "guidelines": "y", "woman": "y",
                    "telegram_username": "t.me/amna_y"})
    assert r.status_code == 302 and r.location.endswith("/my-castle/")
    app.config.update(GOOGLE_CLIENT_ID=None, GOOGLE_CLIENT_SECRET=None, SITE_URL=None)
