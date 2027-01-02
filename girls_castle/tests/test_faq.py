"""The common questions at the foot of the member's home page (app/faq.py)."""
import pytest

from app import faq, free_month
from app.courses import recording, week_plan
from app.i18n import translate
from tests.conftest import login


def _home(client, lang):
    login(client, "member@t.dev")
    client.get(f"/lang/{lang}")
    return client.get("/my-castle/").get_data(as_text=True)


@pytest.mark.parametrize("lang, until", [("ar", "31 يناير 2027"), ("en", "31 Jan 2027")])
def test_last_on_her_home_page_with_the_live_numbers(app, client, data, monkeypatch, lang, until):
    monkeypatch.setattr(free_month, "is_open", lambda now=None: True)
    app.config["FREE_MONTH_UNTIL"] = "2027-01-31"
    page = _home(client, lang)
    part = page[page.index('id="faq"'):page.index("</main>")]
    assert page.index('id="my-castle"') < page.index('id="faq"') and part.count("<details") == len(faq.KEYS) == 12
    assert until in part and ("4 فعاليات ودخلتي غرفتين تدرّب" if lang == "ar" else "4 events and enter 2 practice rooms") in part
    assert "faq." not in part and "{" not in part


def test_free_month_question_goes_with_the_offer(app, client, data):
    page = _home(client, "ar")                       # the offer is off in the tests
    assert "لازم أدفع عشان أدخل؟" not in page and "شهرك المجاني" not in page and "بدفع كيف؟" in page


def test_answers_match_the_rules(app):
    for lang in ("ar", "en"):
        assert str(week_plan.LATE_GRACE.days) in translate("faq.a.late", lang=lang)
        assert str(recording.KEEP_DAYS) in translate("faq.a.voice", lang=lang)
