from datetime import timedelta

import pytest

from app.extensions import db
from app.models import User, Event, EventRSVP, PracticeRoom, Book, CourseModule, Lesson, Enrollment, Program
from app.models.base import utcnow
from app.cli import ensure_reference_data
from tests.conftest import login


def _expire(uid):
    u = db.session.get(User, uid)
    u.trial_ends_at = utcnow() - timedelta(days=1)
    db.session.commit()


def test_new_account_gets_trial_then_locks(app, client, data):
    login(client, "member@t.dev")
    assert client.get("/practice/").status_code == 200
    assert client.get("/coach/").status_code == 200
    _expire(data["member"])
    r = client.get("/practice/")
    assert r.status_code == 302 and "/membership" in r.headers["Location"]
    assert client.get("/coach/").status_code == 302
    assert client.get("/learning/").status_code == 302
    assert client.post("/coach/message", json={"text": "hi"}, headers={"X-CSRFToken": "x"}).status_code == 403
    html = client.get("/my-castle/").get_data(as_text=True)
    assert "/membership" in html


def test_guest_keeps_stories_and_public_event(app, client, data):
    _expire(data["member"])
    login(client, "member@t.dev")
    assert client.get("/book-club/").status_code == 200
    s = Book(kind="short", level="A1", title="My Cat", body="I have a cat.", rights="own")
    db.session.add(s); db.session.commit()
    assert client.get(f"/book-club/{s.id}").status_code == 200
    room = PracticeRoom(title="Thursday", host_id=data["admin"], capacity=40)
    db.session.add(room); db.session.flush()
    pub = Event(kind="official", is_public=True, title="English Club", starts_at=utcnow() + timedelta(minutes=5),
                created_by_id=data["admin"], room_id=room.id, capacity=40)
    room2 = PracticeRoom(title="Members", host_id=data["admin"])
    db.session.add(room2); db.session.flush()
    priv = Event(kind="practice", title="Members only", starts_at=utcnow() + timedelta(days=1), created_by_id=data["admin"], room_id=room2.id)
    db.session.add_all([pub, priv]); db.session.commit()
    client.post(f"/events/{pub.id}/rsvp")
    client.post(f"/events/{priv.id}/rsvp")
    assert EventRSVP.query.filter_by(user_id=data["member"]).count() == 1
    assert client.get(f"/practice/room/{room.id}").status_code == 200
    assert client.get(f"/practice/room/{room2.id}").status_code == 302


def test_admin_activates_membership(app, client, data):
    _expire(data["member"])
    login(client, "admin@t.dev")
    client.post(f"/admin/members/{data['member']}/membership", data={"action": "activate", "plan": "plus", "months": 3})
    u = db.session.get(User, data["member"])
    assert u.access()[0] == "member" and u.membership_plan == "plus"
    client.post("/auth/logout"); login(client, "member@t.dev")
    assert client.get("/practice/").status_code == 200


def test_only_staff_creates_public_events(app, client, data):
    login(client, "member@t.dev")
    start = (utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    client.post("/events/new", data={"title": "Try public", "starts_at": start, "is_public": "1", "kind": "official"})
    ev = Event.query.first()
    assert not ev.is_public and ev.kind == "practice"


def test_scheduled_lesson_hidden_until_release(app, client, data):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1")
    now_l = Lesson(module=m, kind="reading", title_en="Now", title_ar="الآن", position=1)
    later = Lesson(module=m, kind="reading", title_en="Later", title_ar="لاحقًا", position=2, publish_at=utcnow() + timedelta(days=3))
    db.session.add_all([m, now_l, later, Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")])
    db.session.commit()
    login(client, "member@t.dev")
    html = client.get("/courses/speaking-course").get_data(as_text=True)
    assert "Now" in html and "Later" not in html
    assert client.get(f"/courses/lesson/{later.id}").status_code == 404
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    assert "Later" in client.get("/courses/speaking-course").get_data(as_text=True)
    assert client.get("/admin/teach").status_code == 200


def test_trainer_manages_short_reads(app, client, data):
    login(client, "trainer@t.dev")
    client.post("/admin/book-club", data={"kind": "short", "level": "A1", "title": "My Cat", "body": "I have a cat.",
                                          "is_published": "1"})
    assert Book.query.filter_by(title="My Cat", kind="short").first()


def test_membership_page_public(app, client, data):
    html = client.get("/membership").get_data(as_text=True)
    assert "t.me/Ibtihaaalll" in html
    assert client.get("/start").status_code == 200


def test_how_it_works_page(app, client, data):
    for lang in ("ar", "en"):
        client.get(f"/lang/{lang}")
        r = client.get("/how-it-works")
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        assert 'id="step7"' in html and "/membership" in html
    login(client, "member@t.dev")
    assert client.get("/how-it-works").status_code == 200


@pytest.mark.parametrize("lang,free,live,ask", [
    ("ar", "اشتراك العضوات الملتزمات", "لايفان", "اطلبي اشتراككِ المجاني"),
    ("en", "Committed members", "Two live sessions", "Ask for your free membership")])
def test_free_membership_and_course_cards_only(app, client, data, lang, free, live, ask):
    app.config["FOUNDING_UNTIL"] = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    db.session.get(Program, data["program"]).batches[0].capacity = 9
    user = db.session.get(User, data["member"])
    user.preferred_language = lang
    _expire(data["member"])
    client.get(f"/lang/{lang}")
    html = client.get("/membership").get_data(as_text=True)
    assert free in html and html.count(live) == 2
    assert html.index('id="free"') < html.index('id="course-1"') < html.index('id="course-2"')
    assert 'id="founding"' not in html and "$5" not in html and "$10" not in html and "$15" not in html
    assert "/programs/speaking-course" in html                     # level 2 (B1-B2) has a seat to book
    assert "free.f." not in html and "pcourse." not in html        # every text is translated
    assert "$5" not in client.get("/how-it-works").get_data(as_text=True)
    login(client, "member@t.dev")
    assert ask in client.get("/membership").get_data(as_text=True)


def test_admin_reopens_and_closes_the_other_plans(app, client, data):
    login(client, "member@t.dev")
    client.post("/admin/contact/plans", data={"open": "1"})
    assert "$10" not in client.get("/membership").get_data(as_text=True)
    client.post("/auth/logout"); login(client, "admin@t.dev")
    client.post("/admin/contact/plans", data={"open": "1"})
    html = client.get("/membership").get_data(as_text=True)
    assert "$5" in html and "$10" in html and "$15" in html and 'id="free"' in html
    assert "$5" in client.get("/how-it-works").get_data(as_text=True)
    client.post("/admin/contact/plans", data={"open": "0"})
    assert "$10" not in client.get("/membership").get_data(as_text=True)


def test_admin_gives_and_renews_the_free_month(app, client, data):
    _expire(data["member"])
    login(client, "admin@t.dev")
    for _ in range(2):
        client.post(f"/admin/members/{data['member']}/membership", data={"action": "activate", "plan": "free", "months": 1})
    u = db.session.get(User, data["member"])
    assert u.membership_plan == "free" and u.access()[0] == "member" and 58 <= u.access()[1] <= 60


def test_a_course_for_two_levels_shows_only_on_the_card_of_its_first_level(app, client, data):
    """The live level 1 course lists A1-A2 and B1-B2: the level 2 card must not open it."""
    from app.plans import course_cards
    first = Program(slug="level-1", name_en="L1", name_ar="م1", levels="A1-A2,B1-B2", sort_order=-1)
    db.session.add(first); db.session.commit()
    assert [c["program"].slug for c in course_cards()] == ["level-1", "speaking-course"]
