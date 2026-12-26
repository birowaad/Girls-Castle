"""Nothing is hidden by pushing it far off to the left: on Arabic (right-to-left) pages that makes a huge
empty scroll area, and phones open the page on the blank part (the sign-up page did exactly this)."""
import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
FAR_LEFT = re.compile(r"(?<![\w-])(?:left|margin-left|inset-inline-end)\s*:\s*-\d{4,}px")


def test_no_far_left_offsets():
    files = [*APP.glob("templates/**/*.html"), *APP.glob("static/css/*.css"), *APP.glob("static/js/*.js")]
    bad = [str(f.relative_to(APP)) for f in files if FAR_LEFT.search(f.read_text(encoding="utf-8"))]
    assert files and not bad, f"far-left offsets blank out Arabic pages on phones: {bad}"


def test_failed_signup_lists_what_is_missing_at_the_top(app, client):
    page = client.post("/auth/register", data={"full_name": "Huda"}).get_data(as_text=True)
    top = page.split('id="form-problems"')[1].split("<form")[0]
    assert '"#email"' in top and '"#telegram_username"' in top and '"#full_name"' not in top
    assert 'id="form-problems"' not in client.get("/auth/register").get_data(as_text=True)


def test_signup_without_cookies_offers_the_phone_browser(app):
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        no_cookies = app.test_client(use_cookies=False)
        assert no_cookies.get("/auth/register").status_code == 200
        r = no_cookies.post("/auth/register", data={"full_name": "Huda"})
        assert r.status_code == 400 and "data-open-now" in r.get_data(as_text=True)
        # cookies kept but no referrer sent: back to the form with a message, never a bare "Bad Request"
        client = app.test_client()
        client.get("/auth/register")
        r = client.post("/auth/register", data={"full_name": "Huda"})
        assert r.status_code == 302 and r.headers["Location"].endswith("/auth/register")
    finally:
        app.config["WTF_CSRF_ENABLED"] = False
