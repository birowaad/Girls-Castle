"""The speaking placement test on the public home page and the member's home page (Abeer, 2026-12-29)."""
import json

from app.extensions import db
from app.models import PlacementAttempt, User
from tests.conftest import login


def _attempt(data, **kw):
    kw = {"details": json.dumps({"v": 2, "speech_recognised": True}), "suggested_level": "A1-A2", **kw}
    a = PlacementAttempt(user_id=data["member"], quiz_score=0, speaking_score=0, total=0, audio_files="", **kw)
    db.session.add(a); db.session.commit()
    return a


def _main(client, url):
    page = client.get(url + "?lang=en").get_data(as_text=True)
    return page[page.index('<main id="main">'):page.index("</main>")]


def test_visitor_signs_up_then_lands_on_the_test(client, data):
    hero = _main(client, "/").split("</section>")[0]
    assert 'class="lvc" href="/auth/register?next=/placement/"' in hero and "Find your speaking level" in hero


def test_member_sees_the_test_after_her_course_until_she_takes_it(client, data):
    login(client, "member@t.dev")
    assert 'class="lvc" href="/placement/"' in _main(client, "/")
    page = _main(client, "/my-castle/")
    assert page.index('class="hm-course"') < page.index('class="lvc" href="/placement/"') < page.index("hm-folds")
    a = _attempt(data)
    page = _main(client, "/my-castle/")
    assert 'class="lvc"' not in page
    assert f'class="tag hm-level" href="/placement/result/{a.id}"' in page and "Beginner" in page[:page.index("hm-cols")]
    hero = _main(client, "/").split("</section>")[0]
    assert f'class="lvc" href="/placement/result/{a.id}"' in hero and "Beginner" in hero


def test_no_level_is_shown_while_it_is_unknown(client, data):
    login(client, "member@t.dev")
    _attempt(data, details=json.dumps({"v": 2, "speech_recognised": False}))
    hero = _main(client, "/").split("</section>")[0]
    assert "We have your test" in hero and "Beginner" not in hero


def test_confirmed_level_follows_her_account(client, data):
    login(client, "member@t.dev")
    _attempt(data, status="confirmed", confirmed_level="A1-A2")
    db.session.get(User, data["member"]).profile.english_level = "B2-C1"; db.session.commit()
    assert "Advanced" in _main(client, "/").split("</section>")[0]


def test_team_home_has_no_invitation(client, data):
    login(client, "trainer@t.dev")
    assert 'class="lvc"' not in _main(client, "/my-castle/")
