"""Partner calls stay private: never on public pages, and closed to everyone but the pair (and the team)."""
from app.extensions import db
from app.models import ChatMessage, Enrollment, PartnerPair, PracticeRoom, RoomMember
from app.models.base import utcnow
from tests.test_partner_away import as_user, day, enter


def test_partner_calls_are_not_in_the_live_strip_or_the_rooms_list(app, client, data):
    _p, b, ls, _pairs = day(app, client, data, 4)
    for uid in [i for x in PartnerPair.query.filter_by(lesson_id=ls.id) for i in x.ids()]:
        enter(client, uid, ls)
    rooms = PracticeRoom.query.filter_by(kind="pair").all()
    assert len(rooms) == 2 and all(r.is_open and len(r.present()) == 2 for r in rooms)
    links = [f"/practice/room/{r.id}" for r in rooms]
    listed = client.get("/practice/").get_data(as_text=True)            # another pair's room, to a paid student
    assert not any(x in listed for x in links)
    client.post("/auth/logout")
    for url in ("/", "/castle-now"):                                    # a visitor
        page = client.get(url).get_data(as_text=True)
        assert "members talking now" not in page and ls.title_ar not in page
        assert not any(x in page for x in links)
    # an ordinary room is still counted, without the four in their partner calls
    host = db.session.get(PartnerPair, _pairs[0].id).ids()[0]
    club = PracticeRoom(title="Morning chat", host_id=host, capacity=8)
    db.session.add(club)
    db.session.flush()
    for uid in (data["member"], data["member2"], data["trainer"]):
        db.session.add(RoomMember(room_id=club.id, user_id=uid, last_seen=utcnow()))
    db.session.commit()
    assert "1 rooms open · 3 members talking now" in client.get("/castle-now").get_data(as_text=True)


def test_a_student_moved_to_another_pair_loses_the_first_room(app, client, data):
    p, _b, ls, pairs = day(app, client, data, 4)
    a, mate = pairs[0].ids()
    other = pairs[1].ids()[0]
    enter(client, a, ls)                                                # she opens the room first: she is its host
    room_id = db.session.get(PartnerPair, pairs[0].id).room_id
    enter(client, mate, ls)
    as_user(client, data["trainer"])
    client.post(f"/admin/programs/{p.id}/partners", data={"lesson": ls.id, "a": a, "b": other})
    assert a not in db.session.get(PartnerPair, pairs[0].id).ids()
    msg = ChatMessage(room_id=room_id, user_id=mate, body="between us")
    db.session.add(msg)
    db.session.commit()
    as_user(client, a)
    r = client.get(f"/practice/room/{room_id}", follow_redirects=True)
    assert "private partner call" in r.get_data(as_text=True)
    assert client.get(f"/practice/room/{room_id}/messages").status_code == 403
    assert client.post(f"/practice/message/{msg.id}/hide").status_code == 403
    assert client.get(f"/practice/room/{room_id}/files").status_code == 403
    assert client.post(f"/practice/room/{room_id}/close").status_code == 403
    assert client.post(f"/practice/room/{room_id}/split", data={"count": 2}).status_code == 403
    as_user(client, mate)                                               # nothing changed for the one who stayed
    assert client.get(f"/practice/room/{room_id}/messages").status_code == 200
    assert client.post(f"/practice/room/{room_id}/voice/join").status_code == 200


def test_the_room_needs_a_confirmed_seat_in_the_paid_course(app, client, data):
    _p, b, ls, pairs = day(app, client, data, 4)
    a, mate = pairs[0].ids()
    enter(client, a, ls)
    room_id = db.session.get(PartnerPair, pairs[0].id).room_id
    assert client.post(f"/practice/room/{room_id}/voice/join").status_code == 200
    Enrollment.query.filter_by(batch_id=b.id, user_id=a).one().status = "cancelled"
    db.session.commit()
    assert client.post(f"/practice/room/{room_id}/voice/join").status_code == 403
    assert client.get(f"/practice/room/{room_id}/messages").status_code == 403
    as_user(client, mate)
    assert client.get(f"/practice/room/{room_id}").status_code == 200
