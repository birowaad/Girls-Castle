"""Topic slides on the member home page: only the ones the team adds, no default card."""
from app.extensions import db
from app.models import FeaturedTopic
from tests.conftest import login


def test_no_slides_section_until_the_team_adds_one(app, client, data):
    login(client, "member@t.dev")
    page = client.get("/my-castle/").get_data(as_text=True)
    assert "data-slides" not in page
    assert "next-event" in page

    db.session.add(FeaturedTopic(title_en="Book club", title_ar="نادي الكتاب"))
    db.session.commit()
    page = client.get("/my-castle/").get_data(as_text=True)
    assert "data-slides" in page
    assert "نادي الكتاب" in page or "Book club" in page
