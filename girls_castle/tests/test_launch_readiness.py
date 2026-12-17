"""Launch checks: Telegram handle at sign-up, page-language default, reset links when email can't arrive,
uploaded files kept in R2 when it is set up."""
import io

from app.extensions import db
from app.models import User
from tests.conftest import login, make

FORM = {"full_name": "Rania Test", "email": "rania@t.dev", "password": "Strongpass1", "confirm": "Strongpass1",
        "country": "sudan", "preferred_language": "ar", "english_level": "A1-A2", "program_interest": 0,
        "adult": "y", "woman": "y", "guidelines": "y"}


def test_signup_asks_for_telegram_handle(app, client):
    page = client.get("/auth/register").get_data(as_text=True)
    assert 'name="telegram_username"' in page
    assert client.post("/auth/register", data=FORM).status_code == 200          # missing handle -> form again
    assert User.query.filter_by(email="rania@t.dev").first() is None
    assert client.post("/auth/register", data={**FORM, "telegram_username": "@x"}).status_code == 200  # invalid
    r = client.post("/auth/register", data={**FORM, "telegram_username": "https://t.me/rania_test"})
    assert r.status_code == 302
    assert User.query.filter_by(email="rania@t.dev").one().profile.telegram_username == "rania_test"


def test_signup_language_follows_page(app, client):
    client.get("/lang/ar")
    page = client.get("/auth/register").get_data(as_text=True)
    assert '<option selected value="ar">' in page or 'value="ar" selected' in page


def test_reset_without_mail_points_to_team(app, client, data):
    app.config["MAIL_SERVER"] = None
    r = client.post("/auth/reset", data={"email": "member@t.dev"})
    assert r.status_code == 302 and "help=1" in r.location
    page = client.get(r.location).get_data(as_text=True)
    assert app.config["TRAINER_CONTACT_URL"] in page
    # unknown emails get the very same answer
    r2 = client.post("/auth/reset", data={"email": "nobody@t.dev"})
    assert r2.location == r.location


def test_admin_reset_link(app, client, data):
    login(client, "admin@t.dev")
    page = client.get(f"/admin/members/{data['member']}").get_data(as_text=True)
    assert "reset-link" in page
    page = client.post(f"/admin/members/{data['member']}/reset-link").get_data(as_text=True)
    import re
    link = re.search(r'value="http://localhost(/auth/reset/[^"]+)"', page).group(1)
    client.post("/auth/logout")
    assert client.post(link, data={"password": "Newpass1234", "confirm": "Newpass1234"}).status_code == 302
    assert login(client, "member@t.dev", "Newpass1234").status_code == 302


def test_admin_cannot_reset_super_admin_or_trainer_reset_anyone(app, client, data):
    make("admin2@t.dev", "admin", "Second Admin"); db.session.commit()
    login(client, "admin2@t.dev")
    assert client.post(f"/admin/members/{data['admin']}/reset-link").status_code == 403
    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    assert client.post(f"/admin/members/{data['member']}/reset-link").status_code in (302, 403)


def test_upload_goes_to_r2_when_set(app, monkeypatch):
    from werkzeug.datastructures import FileStorage
    from app import uploads, storage
    put = []

    class FakeR2:
        def put_file(self, src, key, mime):
            put.append((key, mime)); import os; os.remove(src)

        def serve(self, key, mime, download_name=None, as_attachment=False):
            return app.response_class("redirect", status=302, headers={"Location": "https://r2.test/" + key})

    monkeypatch.setattr(storage, "r2_configured", lambda cfg=None: True)
    monkeypatch.setattr(storage, "get_storage", lambda name=None: FakeR2())
    with app.test_request_context():
        stored = uploads.save_upload(FileStorage(io.BytesIO(b"%PDF-1.4"), filename="notes.pdf"))
        assert put == [(stored, "application/pdf")]
        resp = uploads.serve_upload(stored)
        assert resp.status_code == 302 and resp.location.endswith(stored)


def test_send_mail_never_raises(app, monkeypatch):
    import smtplib
    from app.services import send_mail

    def boom(*a, **k):
        raise OSError("no route")
    monkeypatch.setattr(smtplib, "SMTP", boom)
    app.config["MAIL_SERVER"] = "smtp.test"
    with app.test_request_context():
        assert send_mail("a@b.c", "s", "b") is False
