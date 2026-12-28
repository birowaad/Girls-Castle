"""Topic slides on the member home page: with none, the card stays but carries only the coach button."""
from app.extensions import db
from app.models import FeaturedTopic
from tests.conftest import login


def _card(client):
    page = client.get("/my-castle/").get_data(as_text=True)
    return page.split("data-slides>")[1].split("</section>")[0]


def test_card_without_slides_has_only_the_button(app, client, data):
    login(client, "member@t.dev")
    card = _card(client)
    assert 'href="/coach/"' in card
    assert "<h2" not in card and "<p" not in card

    db.session.add(FeaturedTopic(title_en="Book club", title_ar="نادي الكتاب"))
    db.session.commit()
    card = _card(client)
    assert "<h2" in card and 'href="/coach/"' not in card
