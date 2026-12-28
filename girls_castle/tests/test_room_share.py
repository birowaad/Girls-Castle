"""Share a practice room's link (Abeer 2026-12-28): on every room's card and inside the room, never on private calls."""
from datetime import timedelta

from app.extensions import db
from app.models import PracticeRoom, RoomMember
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh


def _room(data, **kw):
    r = PracticeRoom(title="Morning chat", host_id=data["member"], capacity=4, ends_at=utcnow() + timedelta(minutes=30), **kw)
    db.session.add(r); db.session.flush()
    db.session.add(RoomMember(room_id=r.id, user_id=data["member"], last_seen=utcnow()))
    db.session.commit()
    return r.id


def test_share_button_on_the_card_and_in_the_room(app, data):
    rid = _room(data)
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    for url in ("/practice/", f"/practice/room/{rid}"):
        html = c.get(url).get_data(as_text=True)
        assert html.count("Share room link") == 1, url
        assert f'href="http://localhost/practice/room/{rid}" data-share' in html, url


def test_breakout_shares_the_main_room(app, data):
    rid = _room(data)
    small = _room(data, parent_id=rid)
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    assert f'href="http://localhost/practice/room/{rid}" data-share' in c.get(f"/practice/room/{small}").get_data(as_text=True)


def test_no_share_button_in_a_private_call(app, data):
    rid = _room(data, kind="live")
    t = Fresh(app.test_client()); login(t, "trainer@t.dev")
    r = t.get(f"/practice/room/{rid}")
    assert r.status_code == 200 and "Share room link" not in r.get_data(as_text=True)


def test_a_signed_out_friend_lands_in_the_room_after_signing_in(app, data):
    rid = _room(data)
    c = Fresh(app.test_client())
    r = c.get(f"/practice/room/{rid}")
    assert r.status_code == 302 and f"next=/practice/room/{rid}" in r.headers["Location"].replace("%2F", "/")
    r = c.post(r.headers["Location"], data={"email": "member2@t.dev", "password": "Password123"})
    assert r.headers["Location"].endswith(f"/practice/room/{rid}")


def test_a_new_friend_keeps_the_room_when_she_goes_to_sign_up(app, data):
    rid = _room(data)
    c = Fresh(app.test_client())
    html = c.get(f"/auth/login?next=/practice/room/{rid}").get_data(as_text=True)
    assert f'/auth/register?next=/practice/room/{rid}' in html.replace("%2F", "/")
    c.get(f"/auth/register?next=/practice/room/{rid}")
    with c.session_transaction() as s:
        assert s["after_signup"] == f"/practice/room/{rid}"


def test_no_share_button_on_a_room_she_may_not_enter(app, data):
    from app.models import Event
    rid = _room(data)
    db.session.add(Event(kind="official", title="Course only", starts_at=utcnow(), created_by_id=data["admin"], room_id=rid,
                         is_published=True, access="paid"))
    db.session.commit()
    c = Fresh(app.test_client()); login(c, "member2@t.dev")
    html = c.get("/practice/").get_data(as_text=True)
    assert "Morning chat" in html and "Share room link" not in html
