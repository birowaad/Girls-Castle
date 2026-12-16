"""Public privacy policy and terms (Google requires a privacy policy URL for Sign in with Google)."""
from flask import g


def _get(client, path, lang):
    with client.session_transaction() as s:
        s["lang"] = lang
    g.pop("lang", None)  # the test fixture keeps one app context, so drop the cached language
    return client.get(path)


def test_privacy_and_terms_public_in_both_languages(app, client):
    for lang, privacy_title, terms_title in (("ar", "سياسة الخصوصية", "شروط الاستخدام"), ("en", "Privacy policy", "Terms of use")):
        r = _get(client, "/privacy", lang)
        assert r.status_code == 200 and privacy_title in r.get_data(as_text=True)
        r = _get(client, "/terms", lang)
        assert r.status_code == 200 and terms_title in r.get_data(as_text=True)


def test_privacy_mentions_google_data_and_links_from_footer(app, client):
    page = _get(client, "/privacy", "en").get_data(as_text=True)
    assert "Sign in with Google" in page and "account ID" in page
    home = client.get("/").get_data(as_text=True)
    assert 'href="/privacy"' in home and 'href="/terms"' in home
    assert "girlscastle.example" not in home


def test_contact_email_from_config(app, client):
    app.config["CONTACT_EMAIL"] = "team@castle.example"
    assert "mailto:team@castle.example" in _get(client, "/privacy", "en").get_data(as_text=True)
    app.config["CONTACT_EMAIL"] = None
