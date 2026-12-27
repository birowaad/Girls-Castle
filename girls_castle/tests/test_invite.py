"""Share box on the member home page: she can keep inviting friends, whatever the state of the founding offer."""
from datetime import timedelta

from app.extensions import db
from app.models.base import utcnow
from tests.conftest import login
from tests.test_founding import _guest, _visit


def test_dashboard_invite_stays_after_the_offer_is_earned(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    guest = _guest(app)
    login(client, "member@t.dev")
    page = client.get("/my-castle/").get_data(as_text=True)
    db.session.refresh(guest)
    assert 'id="invite"' in page and "Invite your friends" in page and f"/r/{guest.ref_code}" in page
    client.post("/auth/logout")
    for n in range(3):
        _visit(client, guest.ref_code, f"10.3.0.{n}")
    db.session.refresh(guest)
    until = guest.founding_until
    assert guest.is_founding
    _visit(client, guest.ref_code, "10.3.0.9")                           # a fourth friend: counted, offer unchanged
    db.session.refresh(guest)
    assert guest.founding_until == until
    login(client, "member@t.dev")
    page = client.get("/my-castle/").get_data(as_text=True)
    assert "Invite more friends" in page and "https://wa.me/?text=" in page and f"/r/{guest.ref_code}" in page
    assert "opened your link so far: 4" in page
    app.config["FOUNDING_UNTIL"] = "off"                                 # offer over: she can still invite
    page = client.get("/my-castle/").get_data(as_text=True)
    assert 'id="invite"' in page and "so far:" not in page


def test_dashboard_invite_is_for_members_only(app, client, data):
    login(client, "admin@t.dev")
    assert 'id="invite"' not in client.get("/my-castle/").get_data(as_text=True)


def test_event_share_script_leaves_the_invite_box_alone(app):
    """app.js cancels every click inside what it matches: it must match share links only, never the invite box."""
    with app.open_resource("static/js/app.js") as f:
        js = f.read().decode()
    assert 'querySelectorAll("a[data-share]")' in js and 'querySelectorAll("[data-share]")' not in js
