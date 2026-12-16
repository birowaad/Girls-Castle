from app.decor import decor_for


def test_pages_get_fitting_art_and_motion():
    assert decor_for("member.honor") == ("rose", "celebrate")
    assert decor_for("coach.page")[1] == "breathe"
    assert decor_for("practice.room")[1] == "still"
    assert decor_for("courses.lesson")[1] == "still"
    assert decor_for("main.home")[1] == "petals"


def test_plain_pages_and_unknown_pages():
    assert decor_for("admin.dashboard") == ("blossom", "sway")
    assert decor_for("admin.members")[1] == "sway"
    assert decor_for("member.certificate") == (None, None)
    assert decor_for(None) == (None, None)
    assert decor_for("some.new_page") == ("blossom", "sway")


def test_honor_background_rendered_and_hidden_from_screen_readers(client, data):
    from tests.conftest import login
    login(client, "member@t.dev")
    html = client.get("/my-castle/honor").get_data(as_text=True)
    assert 'class="bloom bloom-rose bloom-m-celebrate' in html and 'class="celebrate" aria-hidden="true"' in html
