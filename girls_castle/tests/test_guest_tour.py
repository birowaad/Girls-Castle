"""The guest visit (Abeer 2026-12-27): look around the castle without an account. A guest gets a tour with sample data,
a sign-up bar, a door page on members-only links, and never sees members' names, words or files."""
from datetime import timedelta

from flask import g

from app.extensions import db
from app.models import Event, EventRSVP, Post, PracticeRoom, User
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh


def _event(data):
    room = PracticeRoom(title="Travel", host_id=data["member"])
    db.session.add(room); db.session.flush()
    ev = Event(title="Travel talk", starts_at=utcnow() + timedelta(days=1), created_by_id=data["member"],
               room_id=room.id, is_public=True)
    db.session.add(ev); db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["member2"]))
    db.session.commit()
    return ev


def test_tour_opens_without_an_account_in_both_languages(app, data):
    users = User.query.count()
    for lang, title in (("ar", "أهلًا بكِ ضيفةً في القلعة"), ("en", "Welcome to the castle, dear guest")):
        c = Fresh(app.test_client())
        assert 'href="/guest"' in c.get("/").text and 'href="/guest"' in c.get("/auth/login").text
        c.get(f"/lang/{lang}")
        g.pop("lang", None)                 # the test app shares one context between requests
        page = c.get("/guest")
        assert page.status_code == 200 and title in page.text
        assert "gt." not in page.text.replace("gt.css", "").split("<main")[1].split("<script")[0]   # no missing text
        assert 'href="/auth/register"' in page.text
        assert "Sara Member" not in page.text and "Mona Member" not in page.text
    assert User.query.count() == users


def test_bar_follows_her_until_she_leaves(app, data):
    c = Fresh(app.test_client())
    assert "guest-bar" not in c.get("/programs/").text
    c.get("/guest")
    assert "guest-bar" in c.get("/programs/").text
    assert c.post("/guest/leave").headers["Location"].endswith("/")
    assert "guest-bar" not in c.get("/programs/").text


def test_members_pages_stay_closed_and_show_the_door(app, data):
    c = Fresh(app.test_client())
    r = c.get("/practice/")
    assert r.status_code == 302 and "/auth/login" in r.headers["Location"]      # not touring: sign-in as before
    c.get("/guest")
    for path in ("/practice/", "/community/", "/coach/", "/my-castle/", "/my-castle/members", "/courses/speaking-course"):
        r = c.get(path)
        assert r.status_code == 302 and "/guest/door?next=" in r.headers["Location"], path
        door = c.get(r.headers["Location"])
        assert door.status_code == 200 and f"/auth/register?next={path}" in door.text, path
    assert 'href="/level"' in c.get("/guest").text and c.get("/placement/").headers["Location"].endswith("/level")   # open to visitors
    assert "/auth/login" in c.post("/events/1/rsvp").headers["Location"]
    assert "evil.example" not in c.get("/guest/door?next=https://evil.example/").text
    assert "evil.example" not in c.get("/guest/door?next=//evil.example/").text
    assert c.get("/admin/").status_code in (302, 403)


def test_signing_in_ends_the_visit(app, data):
    c = Fresh(app.test_client())
    c.get("/guest")
    login(c, "member@t.dev")
    assert "guest-bar" not in c.get("/programs/").text
    assert c.get("/guest/door?next=/practice/").headers["Location"].endswith("/practice/")
    c.post("/auth/logout")
    assert "guest-bar" not in c.get("/programs/").text


def test_names_and_posts_are_for_members_only(app, data):
    ev = _event(data)
    db.session.add(Post(topic_id=data["topic"], author_id=data["member"], body="My private weekend"))
    db.session.commit()
    pages = (f"/events/{ev.id}", "/events/", f"/community/topic/{data['topic']}")
    c = Fresh(app.test_client())
    for page in pages:
        html = c.get(page).text
        assert "Sara Member" not in html and "Mona" not in html and "My private weekend" not in html, page
    m = Fresh(app.test_client()); login(m, "member2@t.dev")
    seen = [m.get(page).text for page in pages]
    assert "Sara Member" in seen[0] and "Mona Member" in seen[0] and "Sara Member" in seen[1] and "My private weekend" in seen[2]


def test_offers_match_the_membership_page(app, data):
    """The tour promises what is open now: the free month or the free week, and paid plans only while they are open."""
    from app.plans import save_paid_plans_open

    def tour():
        c = Fresh(app.test_client())
        c.get("/lang/en")
        g.pop("lang", None); g.pop("_free_month", None); g.pop("_paid_plans_open", None)
        return c.get("/guest").text.split("<main")[1]

    page = tour()
    assert "7 days with every feature" in page and "See the plans" not in page and "$" not in page
    assert "Committed members" in page and "See the courses" in page
    app.config["FREE_MONTH_UNTIL"] = (utcnow() + timedelta(days=5)).strftime("%Y-%m-%d")
    page = tour()
    assert "A full month with every feature" in page and "First month" in page and "7 days" not in page
    save_paid_plans_open(True)
    db.session.commit()
    page = tour()
    assert "See the plans" in page and "See the courses" not in page
