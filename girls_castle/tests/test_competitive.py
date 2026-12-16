"""The advantages we promise over a Telegram group must exist. One check per claim on the comparison table."""
from app.extensions import db
from app.models import User
from tests.conftest import login


def test_comparison_table_on_public_page(client):
    for lang in ("ar", "en"):
        client.get(f"/lang/{lang}")
        html = client.get("/how-it-works").get_data(as_text=True)
        assert 'id="vs-telegram"' in html and html.count('class="vs-row"') == 9


def test_offline_and_installable(client):
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and "book-club" in sw.get_data(as_text=True)
    assert client.get("/static/manifest.json").status_code == 200
    assert client.get("/static/offline.html").status_code == 200


def test_every_claimed_feature_has_a_working_page(app, client, data):
    from app.book_catalog import seed_catalog
    from app.extensions import db
    from app.models import Book
    seed_catalog(db, Book)
    db.session.commit()
    login(client, "member@t.dev")
    for url in ["/placement/", "/coach/", "/book-club/", "/book-club/1", "/practice/", "/my-castle/members", "/events/"]:
        assert client.get(url).status_code == 200, url
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    for url in ["/admin/placements", "/admin/teach", "/admin/certificates", "/admin/featured", "/admin/book-club"]:
        assert client.get(url).status_code == 200, url


def test_women_only_signup_is_enforced_on_server(app, client):
    r = client.post("/auth/register", data={"full_name": "X Y", "email": "x@y.dev", "password": "Strongpass1", "confirm": "Strongpass1",
                                             "country": "sudan", "preferred_language": "ar", "english_level": "A1-A2",
                                             "program_interest": 0, "adult": "y", "guidelines": "y"})
    assert User.query.filter_by(email="x@y.dev").first() is None
