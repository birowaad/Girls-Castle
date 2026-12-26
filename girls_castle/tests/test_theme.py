"""Day / night mode: the account keeps the choice, the page is told early, and the night palette is readable."""
import importlib.util
import pathlib
import re

import pytest

from app.models import User
from tests.test_app import login

ROOT = pathlib.Path(__file__).resolve().parent.parent
NIGHT = (ROOT / "app/static/css/theme.css").read_text(encoding="utf-8")


def palette(selector):
    body = re.search(re.escape(selector) + r" \{(.*?)\n  \}", NIGHT, re.S)[1]
    return dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6});", body))


def contrast(a, b):
    def lum(h):
        rgb = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in rgb]
        return .2126 * r + .7152 * g + .0722 * b
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + .05) / (y + .05)


@pytest.mark.parametrize("extra,need", [(None, 4.5), ("html.dark.a11y", 7)])
def test_night_text_is_readable_on_every_surface(extra, need):
    p = palette("html.dark")
    p.update(palette(extra) if extra else {})
    surfaces = ["--ivory", "--d-card", "--d-tint", "--d-tint-2", "--d-gold-tint", "--d-ok", "--d-info"]
    inks = ["--d-ink", "--d-soft", "--muted", "--d-accent", "--d-ruby", "--d-gold-ink", "--d-ok-ink", "--d-info-ink"]
    low = [(s, i, round(contrast(p[s], p[i]), 2)) for s in surfaces for i in inks if contrast(p[s], p[i]) < need]
    assert not low
    assert contrast("#ffffff", p["--burgundy"]) >= 7 and contrast("#ffffff", p["--ruby"]) >= 4.5   # buttons
    assert contrast(p["--coral"], p["--card"]) >= 3   # form field borders


def test_choice_is_kept_in_the_account(client, data):
    assert 'data-theme-saved="' not in client.get("/guidelines").text   # visitors: this device only
    login(client, "member@t.dev")
    assert 'data-theme-saved=""' in client.get("/my-castle/").text
    assert client.post("/theme", data={"theme": "dark"}).status_code == 204
    assert User.query.filter_by(email="member@t.dev").one().profile.theme == "dark"
    assert 'data-theme-saved="dark"' in client.get("/my-castle/").text
    assert client.post("/theme", data={"theme": "purple"}).status_code == 400


def test_theme_is_set_before_the_style_sheets_and_switch_is_in_header_and_menu(client, data):
    page = client.get("/").text
    assert page.index("castleTheme") < page.index('rel="stylesheet"')
    assert page.count("data-theme-toggle") == 2
    login(client, "member@t.dev")
    assert client.get("/my-castle/").text.count("data-theme-toggle") == 2


def test_token_script_adds_tokens_once():
    spec = importlib.util.spec_from_file_location("theme_css", ROOT / "tools/theme_css.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    once = tool.css(".a { background: #fff; color: var(--burgundy); } .gold { background: #e2c07f; color: #3b0a10; }", [])
    assert once == (".a { background: var(--d-card, #fff); color: var(--d-accent, var(--burgundy)); } "
                    ".gold { background: #e2c07f; color: #3b0a10; }")
    assert tool.css(once, []) == once
