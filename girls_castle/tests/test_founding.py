"""Founding members: 3 different people open her share link during the launch window → 3 months of full access,
a badge, a lasting discount and a line on certificates. All checks happen on the server."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.founding import ensure_code, record_visit, discounted
from app.models import User, ReferralVisit, MemberAchievement, Certificate, Notification
from app.models.base import utcnow
from tests.conftest import login

BROWSER = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"


def _guest(app):
    u = db.session.get(User, 4)            # member@t.dev from the fixture
    u.membership_status = "expired"        # trial over: a guest
    db.session.commit()
    assert not u.has_full_access
    return u


def _visit(client, code, ip, ua=BROWSER):
    return client.get(f"/r/{code}", headers={"User-Agent": ua}, environ_base={"REMOTE_ADDR": ip})


def test_three_different_visitors_unlock_three_months(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    guest = _guest(app)
    login(client, "member@t.dev")
    page = client.get("/my-castle/founding").get_data(as_text=True)
    db.session.refresh(guest)
    assert guest.ref_code and f"/r/{guest.ref_code}" in page
    code = guest.ref_code
    assert _visit(client, code, "10.0.0.1").status_code == 302          # her own visit (signed in): ignored
    client.post("/auth/logout")

    other = app.test_client()
    _visit(other, code, "10.0.0.2", ua="facebookexternalhit/1.1")       # link-preview robot: ignored
    _visit(other, code, "10.0.0.2", ua="WhatsApp/2.23")
    _visit(other, code, "10.0.0.2")
    _visit(other, code, "10.0.0.2")                                     # same person again: once
    _visit(other, code, "10.0.0.3")
    assert ReferralVisit.query.count() == 2
    db.session.refresh(guest)
    assert not guest.is_founding and not guest.has_full_access
    _visit(other, code, "10.0.0.4")
    db.session.refresh(guest)
    assert guest.is_founding and guest.has_full_access and guest.access()[0] == "member"
    assert 89 <= (guest.founding_until - utcnow()).days <= 90
    assert MemberAchievement.query.filter_by(user_id=guest.id).count() == 1
    assert Notification.query.filter_by(user_id=guest.id, message_key="notif.founding").count() == 1
    assert all(len(v.visitor_hash) == 64 and "10.0.0" not in v.visitor_hash for v in ReferralVisit.query)
    _visit(other, code, "10.0.0.5")                                     # extra visits change nothing
    assert Notification.query.filter_by(user_id=guest.id, message_key="notif.founding").count() == 1


def test_closed_window_and_staff_do_not_count(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() - timedelta(days=2)).strftime("%Y-%m-%d")
    guest = _guest(app)
    guest.ref_code = "abcdefgh"
    db.session.commit()
    for n in range(5):
        _visit(client, "abcdefgh", f"10.1.0.{n}")
    assert ReferralVisit.query.count() == 0 and not db.session.get(User, guest.id).is_founding
    app.config["FOUNDING_UNTIL"] = "off"
    login(client, "member@t.dev")
    assert "plan-founding" not in client.get("/membership").get_data(as_text=True)     # offer switched off
    trainer = db.session.get(User, data["trainer"])
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    trainer.ref_code = "trainer1"
    db.session.commit()
    for n in range(4):
        record_visit(trainer, f"10.2.0.{n}", BROWSER)
    assert not db.session.get(User, trainer.id).is_founding


def test_founding_perks_discount_badge_certificate(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    login(client, "admin@t.dev")
    client.post(f"/admin/members/{data['member']}/membership", data={"action": "founding"})
    u = db.session.get(User, data["member"])
    assert u.is_founding and discounted(10, u) == 8 and discounted(15, u) == 12
    client.post("/auth/logout")
    login(client, "member@t.dev")
    page = client.get("/membership").get_data(as_text=True)
    assert "$8" in page and "$12" in page and 'class="price-was">$10' in page
    assert "plan-founding" in page                                       # the founding plan card
    profile = client.get(f"/my-castle/members/{u.id}").get_data(as_text=True)
    assert "Founding Member" in profile
    cert = Certificate(user_id=u.id, batch_id=data["batch"], program_id=data["program"], code="GC-FOUND-01", name="Sara")
    db.session.add(cert)
    db.session.commit()
    assert "Founding Member · عضوة مؤسِّسة" in client.get("/certificate/GC-FOUND-01").get_data(as_text=True)
    client.post("/auth/logout")
    login(client, "member2@t.dev")
    assert "$8" not in client.get("/membership").get_data(as_text=True)  # others pay the normal price
    client.post("/auth/logout")
    login(client, "admin@t.dev")
    client.post(f"/admin/members/{data['member']}/membership", data={"action": "unfounding"})
    assert not db.session.get(User, data["member"]).is_founding


def test_member_cannot_grant_herself(app, client, data):
    login(client, "member@t.dev")
    r = client.post(f"/admin/members/{data['member']}/membership", data={"action": "founding"})
    assert r.status_code in (302, 403) and not db.session.get(User, data["member"]).is_founding


def test_new_member_lands_on_simple_steps_and_whatsapp(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    r = client.post("/auth/register", data={
        "full_name": "Amna Ali", "email": "amna@t.dev", "password": "Password123", "confirm": "Password123",
        "country": "sudan", "english_level": "A1-A2", "program_interest": 0, "preferred_language": "ar",
        "guidelines": "y", "woman": "y", "adult": "y", "telegram_username": "+249912345678"})
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    assert "/my-castle/founding" in r.headers["Location"] and "welcome=1" in r.headers["Location"]
    page = client.get(r.headers["Location"]).get_data(as_text=True)
    u = User.query.filter_by(email="amna@t.dev").one()
    assert "https://wa.me/?text=" in page and u.ref_code in page and "steps-big" in page
    plans = client.get("/membership").get_data(as_text=True)
    assert plans.index("plan-founding") < plans.index('class="stat">$')          # founding card comes first
    assert "wa.me" in plans and u.ref_code in plans
    app.config["FOUNDING_UNTIL"] = "off"
    client.post("/auth/logout")
    r = client.post("/auth/register", data={
        "full_name": "Hiba Ali", "email": "hiba@t.dev", "password": "Password123", "confirm": "Password123",
        "country": "sudan", "english_level": "A1-A2", "program_interest": 0, "preferred_language": "ar",
        "guidelines": "y", "woman": "y", "adult": "y", "telegram_username": "+249912345678"})
    assert r.headers["Location"].endswith("/my-castle/")


def test_founding_page_shows_one_month_singular(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    app.config["FOUNDING_DAYS"] = 30
    login(client, "member@t.dev")
    page = client.get("/my-castle/founding").get_data(as_text=True)
    assert "1 month" in page
    assert "1 months" not in page


def test_founding_page_shows_two_months_plural(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    app.config["FOUNDING_DAYS"] = 60
    login(client, "member@t.dev")
    page = client.get("/my-castle/founding").get_data(as_text=True)
    assert "2 months" in page


def test_membership_page_shows_one_month(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    app.config["FOUNDING_DAYS"] = 30
    login(client, "member@t.dev")
    page = client.get("/membership").get_data(as_text=True)
    assert "1 month" in page
    assert "1 months" not in page


def test_founding_page_arabic_singular(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    app.config["FOUNDING_DAYS"] = 30
    u = db.session.get(User, data["member"])
    u.preferred_language = "ar"
    db.session.commit()
    login(client, "member@t.dev")
    page = client.get("/my-castle/founding").get_data(as_text=True)
    assert "شهر واحد" in page


def test_founding_page_arabic_plural(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    app.config["FOUNDING_DAYS"] = 60
    u = db.session.get(User, data["member"])
    u.preferred_language = "ar"
    db.session.commit()
    login(client, "member@t.dev")
    page = client.get("/my-castle/founding").get_data(as_text=True)
    assert "شهران" in page


@pytest.mark.parametrize("lang, words, menu", [("en", "3 months", "3 months free"), ("ar", "3 أشهر", "3 أشهر مجانًا")])
def test_offer_is_three_months_everywhere(app, client, data, lang, words, menu):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    assert app.config["FOUNDING_DAYS"] == 90
    db.session.get(User, data["member"]).preferred_language = lang
    db.session.commit()
    login(client, "member@t.dev")
    page = client.get("/my-castle/founding").get_data(as_text=True)
    assert words in page and menu in page                      # offer text and side-menu link
    assert words in client.get("/membership").get_data(as_text=True)


def test_earlier_founding_member_keeps_her_own_end_date(app, client, data):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    u = db.session.get(User, data["member"])
    code = ensure_code(u)
    end = utcnow() + timedelta(days=170)
    u.founding_at, u.founding_until = utcnow(), end
    db.session.commit()
    for n in range(4):
        _visit(app.test_client(), code, f"10.0.1.{n}")
    db.session.refresh(u)
    assert u.founding_until == end
