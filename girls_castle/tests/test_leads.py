"""Where members come from, and who wants the next course (app/leads.py); the free-month line on the homepage."""
import re
from datetime import timedelta
from html import unescape
from urllib.parse import unquote

import pytest

from app.extensions import db
from app.models import Batch, Enrollment, PlacementAttempt, Program, User
from app.models.base import utcnow
from app.telegram import team
from tests.conftest import login
from tests.test_signup_landing import FORM


@pytest.fixture
def alerts(monkeypatch):
    got = []
    monkeypatch.setattr(team, "alert", lambda key, text: got.append((key, text)) or True)
    return got


def _join(client, email="amna@t.dev", **extra):
    r = client.post("/auth/register", data={**FORM, "full_name": "Amna Ali", "email": email, **extra})
    assert r.status_code == 302
    return User.query.filter_by(email=email).one()


@pytest.mark.parametrize("path,referrer,source", [
    ("/auth/register?ref=telegram", None, "telegram"),
    ("/?utm_source=FB&utm_medium=post", None, "facebook"),
    ("/?ref=<b>My Post</b>", None, "bmypostb"),
    ("/", "https://l.facebook.com/l.php", "facebook"),
    ("/", "android-app://org.telegram.messenger/", "telegram"),
    ("/", "https://www.google.com/", "google"),
    ("/", "https://accounts.google.com/", None),
    ("/", "https://notfacebook.com/", None),
    ("/?fbclid=abc", None, "facebook"),
    ("/level?ref=fb", None, "facebook"),
    ("/", None, None)])
def test_source_is_saved_at_signup(client, data, alerts, path, referrer, source):
    client.get(path, headers={"Referer": referrer} if referrer else {})
    client.get("/auth/register", headers={"Referer": "http://localhost/"})      # moving inside the site changes nothing
    assert _join(client).profile.signup_source == source


def test_named_link_wins_and_friend_link_counts(app, client, data, alerts):
    owner = db.session.get(User, data["member"])
    owner.ref_code = "abcd2345"
    db.session.commit()
    client.get("/r/abcd2345")
    assert _join(client).profile.signup_source == "friend"
    client.post("/auth/logout")
    client.get("/", headers={"Referer": "https://t.me/"})
    client.get("/?ref=whatsapp")
    assert _join(client, "b@t.dev").profile.signup_source == "whatsapp"
    assert "واتساب" in alerts[-1][1]


def _fill(data):
    """The only seat of the speaking course is taken by someone else."""
    p = Program.query.filter_by(slug="speaking-course").one()
    b = Batch.query.filter_by(program_id=p.id).one()
    db.session.add(Enrollment(user_id=data["member2"], batch_id=b.id, status="active"))
    db.session.commit()
    return p, b


def test_member_asks_for_the_next_batch(client, data, alerts):
    login(client, "member@t.dev")
    assert 'id="next-batch"' not in client.get("/programs/speaking-course").get_data(as_text=True)   # a seat is free
    p, b = _fill(data)
    assert 'id="next-batch"' in client.get("/programs/speaking-course").get_data(as_text=True)
    for _ in range(2):
        client.post("/programs/speaking-course/next-batch")
    u = db.session.get(User, data["member"])
    assert u.profile.program_interest_id == p.id and u.profile.course_interest_at and len(alerts) == 1
    assert 'name="off"' in client.get("/programs/speaking-course").get_data(as_text=True)
    assert client.get("/membership").status_code == 200
    client.post("/auth/logout")
    login(client, "admin@t.dev")
    page = client.get("/admin/leads").get_data(as_text=True)
    assert "Sara Member" in page and "Mona Member" not in page and "/auth/register?ref=telegram" in page and "/level?ref=telegram" in page
    db.session.add(Enrollment(user_id=u.id, batch_id=b.id, status="pending", created_at=utcnow() + timedelta(minutes=1)))
    db.session.commit()
    assert "Sara Member" not in client.get("/admin/leads").get_data(as_text=True)      # she has a seat now
    client.post("/auth/logout")
    login(client, "member@t.dev")
    client.post("/programs/speaking-course/next-batch", data={"off": "1"})
    assert db.session.get(User, u.id).profile.course_interest_at is None


def test_visitor_keeps_her_request_through_signup(client, data, alerts):
    p, _ = _fill(data)
    page = client.get("/programs/speaking-course").get_data(as_text=True)
    assert f"/auth/register?program={p.id}&amp;next_batch=1" in page
    client.get(f"/auth/register?program={p.id}&next_batch=1")
    assert _join(client, program_interest=p.id).profile.course_interest_at


def test_admin_sees_interest_and_source(client, data):
    p = Program.query.filter_by(slug="speaking-course").one()
    pr = db.session.get(User, data["member"]).profile
    pr.program_interest_id, pr.signup_source = p.id, "facebook"
    db.session.commit()
    login(client, "admin@t.dev")
    client.set_cookie("lang", "ar")
    head, *rows = client.get("/admin/reports/members.csv").get_data(as_text=True).splitlines()
    assert head.endswith("program_interest,next_course_request,source,telegram")
    row = next(r for r in rows if "member@t.dev" in r)
    assert p.name_ar in row or p.name_en in row
    assert "فيسبوك" in row or "Facebook" in row
    for url in ("/admin/members", f"/admin/members/{data['member']}"):
        html = client.get(url).get_data(as_text=True)
        assert "Facebook" in html or "فيسبوك" in html


def test_leads_page_is_for_admins(client, data):
    login(client, "trainer@t.dev")
    assert client.get("/admin/leads").status_code == 403


def test_home_says_the_first_month_is_free_while_the_offer_runs(app, client, data):
    client.set_cookie("lang", "ar")
    assert 'id="free-line"' not in client.get("/").get_data(as_text=True)      # the tests' default: offer off
    app.config["FREE_MONTH_UNTIL"] = "2099-01-31"
    assert "أول شهر مجانًا، لحدي 31 يناير" in client.get("/").get_data(as_text=True)
    login(client, "member@t.dev")
    assert 'id="free-line"' not in client.get("/").get_data(as_text=True)


def _tested(user_id, level="A1-A2"):
    a = PlacementAttempt(user_id=user_id, suggested_level=level, confirmed_level=level, status="confirmed", details='{"v": 2}')
    db.session.add(a)
    db.session.commit()
    return a


def _chats(html):
    return [unquote(unescape(x)) for x in re.findall(r'href="(https://t\.me/[^"]+\?text=[^"]+)"', html)]


def test_after_asking_she_can_message_the_teacher(client, data, alerts):
    p, _ = _fill(data)
    _tested(data["member"])
    login(client, "member@t.dev")
    assert not _chats(client.get("/programs/speaking-course").get_data(as_text=True))
    client.post("/programs/speaking-course/next-batch")
    link, = _chats(client.get("/programs/speaking-course").get_data(as_text=True))
    assert link.startswith("https://t.me/Ibtihaaalll?text=") and "Sara" in link and "A1–A2" in link and p.name_en in link
    assert "Member" not in link and "member@t.dev" not in link           # her first name only


def test_result_page_leads_to_the_teacher(app, client, data):
    from app import contact
    a = _tested(data["member"])
    login(client, "member@t.dev")
    page = client.get(f"/placement/result/{a.id}").get_data(as_text=True)
    link, = _chats(page)
    assert "/Ibtihaaalll?" in link and "A1–A2" in link and "Speaking Course: Level 1" in link and "Sara" in link
    with app.test_request_context():
        contact.save("https://example.com/ask")
        db.session.commit()
        assert contact.teacher_link("B1") == "https://example.com/ask"      # not Telegram: the link alone
        contact.save("@New_Teacher")
        link = unquote(contact.teacher_link("B1"))
        assert link.startswith("https://t.me/New_Teacher?text=") and "B1" in link


def test_admin_messages_each_one_and_marks_her(client, data):
    p = Program.query.filter_by(slug="speaking-course").one()
    for key, handle in (("member", "sara_m"), ("member2", None)):
        pr = db.session.get(User, data[key]).profile
        pr.program_interest_id, pr.telegram_username = p.id, handle
    a = _tested(data["member"])
    mark = f"/admin/leads/{data['member']}/contacted?show=new"
    login(client, "member@t.dev")
    assert client.post(mark).status_code in (302, 403)
    assert db.session.get(User, data["member"]).profile.lead_contacted_at is None
    client.post("/auth/logout")
    login(client, "admin@t.dev")
    page = client.get("/admin/leads").get_data(as_text=True)
    link, = _chats(page)
    assert link.startswith("https://t.me/sara_m?text=") and "Sara" in link and "https://t.me/Ibtihaaalll" in link and "A1–A2" in link
    assert "Mona Member" in page and f"/placement/result/{a.id}" in page
    assert "Mona Member" not in client.get("/admin/leads?tested=1").get_data(as_text=True)
    assert "show=new" in client.post(mark).location
    assert "Sara Member" not in client.get("/admin/leads").get_data(as_text=True)
    assert "Sara Member" in client.get("/admin/leads?show=done").get_data(as_text=True)
    pr = db.session.get(User, data["member"]).profile                      # she asks again later: back on the list
    pr.course_interest_at = utcnow() + timedelta(minutes=1)
    db.session.commit()
    assert "Sara Member" in client.get("/admin/leads").get_data(as_text=True)
    pr.course_interest_at = None
    db.session.commit()
    client.post(mark, data={"off": "1"})
    assert "Sara Member" in client.get("/admin/leads?show=new").get_data(as_text=True)
