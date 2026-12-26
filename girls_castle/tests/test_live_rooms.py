"""Timed live practice rooms: the creator picks the seats and the length, a countdown shows in the room,
the room closes by itself, seats free up when someone leaves without pressing Leave."""
from datetime import timedelta

from app.extensions import db
from app.models import PracticeRoom, RoomMember, Event
from app.models.base import utcnow
from tests.conftest import make
from tests.test_voice import Fresh, login


def _new(client, **form):
    data = {"title": "Pair practice", "capacity": "2", "minutes": "20"}
    data.update(form)
    r = client.post("/practice/new", data=data)
    assert r.status_code == 302
    return PracticeRoom.query.order_by(PracticeRoom.id.desc()).first()


def test_creator_picks_seats_and_length(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    room = _new(a)
    assert room.capacity == 2 and room.duration_minutes == 20
    assert 19 * 60 < room.seconds_left() <= 20 * 60
    room2 = _new(a, title="Long chat", capacity="6", minutes="25")
    assert room2.capacity == 6 and room2.duration_minutes == 25
    room3 = _new(a, title="Odd length", minutes="90")
    assert room3.duration_minutes == 20                                     # only the offered lengths
    page = a.get(f"/practice/room/{room.id}").get_data(as_text=True)
    assert 'data-left="' in page and "data-timer" in page and "2 minutes left" in page


def test_list_shows_live_full_and_time(app, data):
    a, b, c = (Fresh(app.test_client()) for _ in range(3))
    login(a, "member@t.dev"); login(b, "member2@t.dev"); login(c, "admin@t.dev")
    room = _new(a)
    html = b.get("/practice/").get_data(as_text=True)
    assert "LIVE" in html and "20 min left" in html and "Join the room" in html and 'id="new-room"' in html
    assert b.get(f"/practice/room/{room.id}").status_code == 200              # second seat of the pair
    html = c.get("/practice/").get_data(as_text=True)
    assert "FULL" in html and "Room is full" in html
    # a third member may not take a seat
    make("m3@t.dev", "member", "Third")
    db.session.commit()
    d = Fresh(app.test_client()); login(d, "m3@t.dev")
    r = d.get(f"/practice/room/{room.id}")
    assert r.status_code == 302 and "/practice/" in r.headers["Location"]


def test_seat_frees_when_someone_drifts_away(app, data):
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    room = _new(a, capacity="2")
    # the creator closed her phone: no check-in for a while, so she no longer holds a seat
    m = RoomMember.query.filter_by(room_id=room.id, user_id=data["member"]).one()
    m.last_seen = utcnow() - timedelta(minutes=5); db.session.commit()
    assert len(room.present()) == 0
    assert b.get(f"/practice/room/{room.id}").status_code == 200
    # the chat poll keeps her present
    b.get(f"/practice/room/{room.id}/messages")
    assert [x.user_id for x in room.present()] == [data["member2"]]


def test_room_closes_by_itself(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    room = _new(a)
    j = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    assert a.get(f"/practice/room/{room.id}/messages").get_json()["left"] > 0
    room.ends_at = utcnow() - timedelta(seconds=1); db.session.commit()
    d = a.get(f"/practice/room/{room.id}/messages").get_json()
    assert d["open"] is False and d["left"] == 0
    db.session.refresh(room)
    assert room.is_open is False
    assert a.get(f"/practice/room/{room.id}/voice/poll?sid={j['sid']}").status_code == 403     # the call ends
    assert a.post(f"/practice/room/{room.id}/messages", json={"body": "hi"}).status_code == 403
    assert "Pair practice" not in a.get("/practice/").get_data(as_text=True)


def test_list_visit_closes_expired_rooms(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    room = _new(a)
    room.ends_at = utcnow() - timedelta(minutes=1); db.session.commit()
    a.get("/practice/")
    db.session.refresh(room)
    assert not room.is_open


def test_host_can_add_five_minutes(app, data):
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    room = _new(a, capacity="4")
    b.get(f"/practice/room/{room.id}")
    assert b.post(f"/practice/room/{room.id}/extend").status_code == 403      # only the host
    before = room.ends_at
    a.post(f"/practice/room/{room.id}/extend")
    db.session.refresh(room)
    assert room.ends_at == before + timedelta(minutes=5) and room.duration_minutes == 25
    for _ in range(10):
        a.post(f"/practice/room/{room.id}/extend")
    db.session.refresh(room)
    assert room.duration_minutes == 60                                        # never past an hour


def test_45_minute_room(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    assert 'name="minutes" value="45"' in a.get("/practice/").get_data(as_text=True)
    room = _new(a, minutes="45")
    assert room.duration_minutes == 45
    left = a.get(f"/practice/room/{room.id}/messages").get_json()["left"]     # what the countdown and the notes use
    assert 44 * 60 < left <= 45 * 60
    for _ in range(5):
        a.post(f"/practice/room/{room.id}/extend")
    db.session.refresh(room)
    assert room.duration_minutes == 60                                        # +5 still stops at an hour


def test_breakouts_end_with_the_main_room(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    room = _new(a, capacity="6")
    a.post(f"/practice/room/{room.id}/split", data={"count": "2"})
    assert room.breakouts and all(b.ends_at == room.ends_at for b in room.breakouts)
    room.ends_at = utcnow() - timedelta(seconds=1)
    for b in room.breakouts:
        b.ends_at = room.ends_at
    db.session.commit()
    a.get("/practice/")
    assert all(not b.is_open for b in room.breakouts)


def test_event_room_closes_after_the_event_and_hides_before(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    start = utcnow() + timedelta(days=1)
    a.post("/events/new", data={"title": "Tomorrow talk", "starts_at": start.strftime("%Y-%m-%dT%H:%M"), "duration": "45"})
    ev = Event.query.filter_by(title="Tomorrow talk").one()
    assert ev.room.ends_at == ev.starts_at + timedelta(minutes=75)
    assert "Tomorrow talk" not in a.get("/practice/").get_data(as_text=True)  # appears when the event starts
    ev.starts_at = utcnow() - timedelta(minutes=5); db.session.commit()
    assert "Tomorrow talk" in a.get("/practice/").get_data(as_text=True)
