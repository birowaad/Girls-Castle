"""The members' guide on its public page: /guide and /guide.pdf open without an account."""
from pathlib import Path

from app.main.routes import GUIDE_PAGES, GUIDE_PDF
from tests.conftest import login


def test_guide_opens_without_an_account(app, client):
    page = client.get("/guide").get_data(as_text=True)
    assert 'dir="rtl"' in page and 'href="/auth/register"' in page and 'property="og:image"' in page
    folder = Path(app.static_folder)
    for n, title in enumerate(GUIDE_PAGES, 1):
        assert title in page and f"/static/guide/page-{n:02d}.webp" in page
        assert (folder / f"guide/page-{n:02d}.webp").is_file()
    assert 'dir="ltr"' in client.get("/guide?lang=en").get_data(as_text=True)[:200]


def test_pdf_has_a_lasting_address(app, client):
    r = client.get("/guide.pdf", follow_redirects=True)
    assert r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:4] == b"%PDF"
    assert GUIDE_PDF in r.request.path


def test_links_to_the_guide(app, client, data):
    assert 'href="/guide"' in client.get("/").get_data(as_text=True)
    assert 'href="/guide"' in client.get("/start").get_data(as_text=True)
    login(client, "member@t.dev")
    assert 'href="/guide"' in client.get("/my-castle/").get_data(as_text=True)
    assert 'id="gd-join"' not in client.get("/guide").get_data(as_text=True)      # she has an account already
