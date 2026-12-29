"""Membership 'Subscribe via Telegram' goes to the teacher's own account (admin-editable), not the channel."""
import re

from app.contact import normalize, trainer_contact_url
from app.extensions import db
from app.models import SiteSetting
from tests.conftest import login


def _subscribe_links(html):
    """Where the buttons go; the ready greeting after "?text=" is checked in test_leads.py."""
    return [x.split("?text=")[0] for x in re.findall(r'href="([^"]+)"[^>]*>[^<]*(?:تواصلي مع المعلمة|Message the teacher|اشتركي عبر تلغرام|Subscribe via Telegram)', html)]


def test_membership_buttons_go_to_teacher(app, client, data):
    html = client.get("/membership").get_data(as_text=True)
    links = _subscribe_links(html)
    assert links and all(l == "https://t.me/Ibtihaaalll" for l in links)
    assert "@Ibtihaaalll" in html
    # the community channel is still in the footer
    assert "t.me/+dRCjMq1wELA4YmNk" in html


def test_normalize():
    assert normalize("@IBTIHAAALLL") == "https://t.me/IBTIHAAALLL"
    assert normalize("t.me/someone") == "https://t.me/someone"
    assert normalize("https://wa.me/249900000000") == "https://wa.me/249900000000"
    assert normalize("not a link at all") is None
    assert normalize("") is None


def test_admin_changes_contact(app, client, data):
    login(client, "admin@t.dev")
    assert client.get("/admin/contact").status_code == 200
    client.post("/admin/contact", data={"trainer_contact_url": "@NewTeacher"})
    row = db.session.get(SiteSetting, "trainer_contact_url")
    assert row and row.value == "https://t.me/NewTeacher"
    html = client.get("/membership").get_data(as_text=True)
    assert all(l == "https://t.me/NewTeacher" for l in _subscribe_links(html))
    # bad input is refused and keeps the old value
    client.post("/admin/contact", data={"trainer_contact_url": "hello world"})
    assert db.session.get(SiteSetting, "trainer_contact_url").value == "https://t.me/NewTeacher"
    # empty = back to the default
    client.post("/admin/contact", data={"trainer_contact_url": ""})
    assert db.session.get(SiteSetting, "trainer_contact_url") is None
    with app.test_request_context():
        assert trainer_contact_url() == "https://t.me/Ibtihaaalll"


def test_members_cannot_edit_contact(app, client, data):
    login(client, "member@t.dev")
    assert client.get("/admin/contact").status_code in (302, 403, 404)
