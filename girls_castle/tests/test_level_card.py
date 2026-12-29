"""The speaking placement test inside the course card of the member's home page (Abeer, 2026-12-29)."""
import json

from app.extensions import db
from app.models import Enrollment, PlacementAttempt, User
from tests.conftest import login

LINE = 'class="lvc" href="/placement/"'


def _attempt(data, **kw):
    kw = {"details": json.dumps({"v": 2, "speech_recognised": True}), "suggested_level": "A1-A2", **kw}
    a = PlacementAttempt(user_id=data["member"], quiz_score=0, speaking_score=0, total=0, audio_files="", **kw)
    db.session.add(a); db.session.commit()
    return a


def _seat(data, status="active", batch="batch"):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data[batch], status=status)); db.session.commit()


def _main(client, url="/my-castle/"):
    page = client.get(url + "?lang=en").get_data(as_text=True)
    return page[page.index('<main id="main">'):page.index("</main>")]


def _card(page):
    return page[page.index('class="hm-course"'):].split("</section>")[0]


def test_inside_the_first_course_card_only(client, data):
    _seat(data); _seat(data, batch="batch2")
    login(client, "member@t.dev")
    page = _main(client)
    assert page.count('class="hm-course"') == 2 and page.count('class="lvc"') == 1
    card = _card(page)
    assert card.index("Open the course") < card.index(LINE)


def test_inside_the_invitation_without_a_course(client, data):
    login(client, "member@t.dev")
    page = _main(client)
    assert LINE in _card(page) and page.count('class="lvc"') == 1
    assert 'class="lvc"' not in _main(client, "/")       # moved away from the public page


def test_waiting_for_payment_still_sees_it_once(client, data):
    _seat(data, "pending")
    login(client, "member@t.dev")
    page = _main(client)
    assert 'class="hm-course"' not in page and page.count(LINE) == 1


def test_after_the_test_her_level_opens_the_result(client, data):
    login(client, "member@t.dev")
    a = _attempt(data)
    page = _main(client)
    assert 'class="lvc"' not in page
    assert f'class="tag hm-level" href="/placement/result/{a.id}"' in page and "Beginner" in page[:page.index("hm-cols")]


def test_confirmed_level_follows_her_account(client, data):
    login(client, "member@t.dev")
    _attempt(data, status="confirmed", confirmed_level="A1-A2")
    db.session.get(User, data["member"]).profile.english_level = "B2-C1"; db.session.commit()
    page = _main(client)
    assert "Advanced" in page[:page.index("hm-cols")]


def test_team_home_has_no_invitation(client, data):
    login(client, "trainer@t.dev")
    assert 'class="lvc"' not in _main(client)
