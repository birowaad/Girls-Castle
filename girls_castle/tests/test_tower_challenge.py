"""«تحدي برج يناير»: one card added to members, two levels, ready topics, private sessions, stones for coming."""
import re
from datetime import date, datetime, timedelta

import pytest

from app import tower_challenge as svc
from app.extensions import db
from app.journey import contribution
from app.models import (Event, Notification, PracticeRoom, ReminderLog, TowerCard, TowerChallenge, TowerSeat, TRACKS, User,
                        VoiceSession)
from app.models.base import utcnow
from app.telegram.reminders import run_due_reminders
from app.tower_challenge_bank import BANK
from tests.conftest import login
from tests.test_voice import Fresh


def sudan(dt):
    return dt + timedelta(hours=2)


@pytest.fixture
def ch(app, data, client):
    """A draft made by the admin, starting tomorrow, every setting at its default."""
    login(client, "admin@t.dev")
    client.post("/admin/tower-challenges")
    c = TowerChallenge.query.one()
    c.starts_on = svc.sudan_today() + timedelta(days=1)
    db.session.commit()
    return c


def add(client, ch, user_id, track="A2-B1"):
    return client.post(f"/admin/tower-challenges/{ch.id}/members", data={"user_id": user_id, "track": track}, follow_redirects=True)


def publish(client, ch, on="1"):
    return client.post(f"/admin/tower-challenges/{ch.id}/publish", data={"on": on}, follow_redirects=True).get_data(as_text=True)


def switch(client, email):
    client.get("/auth/logout")
    client.post("/auth/logout")
    login(client, email)


def first_event(ch, track="A2-B1"):
    return svc.day_cards(ch)[(track, 1)].event


def talk(ev, user_id, minutes, room=None):
    db.session.add(VoiceSession(user_id=user_id, room_id=(room or ev.room).id, sid="x", seconds=minutes * 60))
    db.session.commit()


def test_new_challenge_has_ready_cards_sunday_wednesday_thursday(app, data, client):
    login(client, "admin@t.dev")
    client.post("/admin/tower-challenges")
    c = TowerChallenge.query.one()
    assert (c.local_time, c.duration_minutes, c.capacity, c.min_per_week, c.weeks) == ("20:00", 25, 12, 2, 3)
    assert [d.weekday() for _, _, d in svc.sessions(c)] == [6, 2, 3] * 3          # Sunday, Wednesday, Thursday
    assert not c.is_published and Event.query.count() == 0
    for track in TRACKS:
        cards = [svc.day_cards(c)[(track, n)] for n in range(1, 10)]
        assert not any(x.is_blank for x in cards)
        assert [x.title_en for x in cards] == [row[1] for row in BANK[track][:9]]
        assert all(x.practice_ar and len(x.word_list()) == 4 and all(ar for _, ar in x.word_list()) for x in cards)
    assert svc.first_start(date(2026, 12, 28)) == date(2027, 1, 10) and svc.first_start(date(2027, 1, 24)) == date(2027, 1, 31)


def test_publish_makes_private_sessions_and_tells_members(client, data, ch):
    add(client, ch, data["member"])
    assert Notification.query.filter_by(message_key="notif.tower_added").count() == 0     # still a draft
    publish(client, ch)
    assert Event.query.count() == 18
    ev = first_event(ch)
    assert sudan(ev.starts_at).strftime("%H:%M") == "20:00" and ev.room.capacity == 12
    assert [n.user_id for n in Notification.query.filter_by(message_key="notif.tower_added")] == [data["member"]]
    publish(client, ch)                                                                    # again: nothing twice
    assert Event.query.count() == 18 and Notification.query.filter_by(message_key="notif.tower_added").count() == 1

    # her page: her level only, and a card opens on its own day
    switch(client, "member@t.dev")
    page = client.get(f"/my-castle/challenge/{ch.id}").get_data(as_text=True)
    assert "My day" in page and "A habit that changed me" not in page and "What is the first thing you do in the morning?" not in page
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 200
    assert client.get(f"/practice/room/{first_event(ch, 'B1-B2').room_id}").status_code == 302
    assert ch.title_en in client.get("/my-castle/").get_data(as_text=True)
    r = client.get(f"/events/{ev.id}")
    assert r.status_code == 302 and f"/my-castle/challenge/{ch.id}" in r.location
    assert ev.title not in client.get("/events/").get_data(as_text=True)

    # a member with full access who was not added sees nothing and cannot enter
    db.session.get(User, data["member2"]).plan = "monthly"
    db.session.commit()
    switch(client, "member2@t.dev")
    assert client.get(f"/my-castle/challenge/{ch.id}").status_code == 302
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 302
    assert client.get(f"/my-castle/events/{ev.id}.ics").status_code == 403
    assert client.post(f"/events/{ev.id}/rsvp", data={"action": "join"}).location.endswith("/events/")
    assert ch.title_en not in client.get("/my-castle/").get_data(as_text=True)
    for url in ("/admin/tower-challenges", f"/admin/tower-challenges/{ch.id}", f"/admin/tower-cards/{ev.tower_card_id}"):
        assert client.get(url).status_code == 403


def test_card_opens_on_its_day_and_shows_in_the_room(client, data, ch):
    add(client, ch, data["member"])
    publish(client, ch)
    card = svc.day_cards(ch)[("A2-B1", 1)]
    now = utcnow()
    card.event.starts_at = card.starts_at = now + timedelta(minutes=5)
    db.session.commit()
    switch(client, "member@t.dev")
    if sudan(now).date() == sudan(card.starts_at).date():
        page = client.get(f"/my-castle/challenge/{ch.id}").get_data(as_text=True)
        assert "What is the first thing you do in the morning?" in page and f"/practice/room/{card.event.room_id}" in page
    room = client.get(f"/practice/room/{card.event.room_id}").get_data(as_text=True)
    assert "What is the first thing you do in the morning?" in room


def test_reminders_go_to_the_seats_of_that_level(app, client, data, ch):
    add(client, ch, data["member"], "A2-B1")
    add(client, ch, data["member2"], "B1-B2")
    publish(client, ch)
    ev = first_event(ch)
    with app.test_request_context(base_url="http://localhost"):
        run_due_reminders(ev.starts_at - timedelta(minutes=50))
    logs = {(r.event_id, r.user_id) for r in ReminderLog.query}
    assert logs == {(ev.id, data["member"]), (first_event(ch, "B1-B2").id, data["member2"])}


def test_stones_and_points_only_for_coming(client, data, ch):
    add(client, ch, data["member"])
    add(client, ch, data["member2"])
    publish(client, ch)
    ev = first_event(ch)
    ev.starts_at = utcnow() - timedelta(hours=1)
    db.session.commit()
    member, member2, admin = (db.session.get(User, data[k]) for k in ("member", "member2", "admin"))
    small = PracticeRoom(title="b", host_id=admin.id, parent_id=ev.room_id)
    db.session.add(small)
    talk(ev, member.id, 9)
    assert contribution(member)["events"] == 0
    talk(ev, member.id, 7, room=small)              # the breakout room counts with the main one: 16 minutes
    talk(ev, member2.id, 5)
    assert contribution(member)["events"] == 1 and contribution(member2)["events"] == 0 and contribution(admin)["events"] == 0
    v = svc.member_view(ch, "A2-B1", member)
    assert (v["stones"], v["group"], v["total"]) == (1, 1, 9)
    html = client.get(f"/admin/tower-challenges/{ch.id}").get_data(as_text=True)
    assert "came: 1" in html
    # the sessions have started: the days are kept, and the challenge cannot be deleted
    client.post(f"/admin/tower-challenges/{ch.id}/delete")
    assert TowerChallenge.query.count() == 1


def settings(ch, **over):
    return {"title_ar": ch.title_ar, "title_en": ch.title_en, "starts_on": ch.starts_on.isoformat(), "weeks": ch.weeks,
            "local_time": ch.local_time, "duration": ch.duration_minutes, "capacity": ch.capacity,
            "min_per_week": ch.min_per_week, "weekdays": ch.weekday_list(), **over}


def test_settings_move_the_sessions_once(client, data, ch):
    add(client, ch, data["member"])
    publish(client, ch)
    room = first_event(ch).room_id
    client.post(f"/admin/tower-challenges/{ch.id}", data=settings(ch, local_time="21:00", duration="30"))
    ev = first_event(ch)
    assert sudan(ev.starts_at).strftime("%H:%M") == "21:00" and ev.duration_minutes == 30 and ev.room_id == room
    assert Notification.query.filter_by(message_key="notif.tower_changed").count() == 1       # one notice, not nine
    assert Notification.query.filter_by(message_key="notif.event_moved").count() == 0
    client.post(f"/admin/tower-challenges/{ch.id}", data=settings(ch, weeks=2))
    assert Event.query.count() == 12 and TowerCard.query.filter_by(kind="day").count() == 18
    # more sessions than ready topics: the empty cards must be written before publishing
    client.post(f"/admin/tower-challenges/{ch.id}", data=settings(ch, weeks=4, weekdays=[0, 1, 2, 3]))
    assert sum(c.is_blank for c in svc.day_cards(ch).values()) == 8
    publish(client, ch, "0")
    assert Event.query.count() == 0
    publish(client, ch)
    assert not ch.is_published


def test_edit_a_card_and_move_one_session(client, data, ch):
    add(client, ch, data["member"])
    publish(client, ch)
    ev = first_event(ch)
    card, other = ev.tower_card, svc.day_cards(ch)[("A2-B1", 2)].event.starts_at
    assert client.get(f"/events/{ev.id}/edit").location.endswith(f"/admin/tower-cards/{card.id}")
    form = {"title_ar": "موضوع جديد", "title_en": "New topic", "questions": "One?\n\nTwo?", "words": "a = ب", "practice_ar": "تمرين",
            "starts_at": (sudan(ev.starts_at) + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M")}
    client.post(f"/admin/tower-cards/{card.id}", data=form)
    assert card.question_list() == ["One?", "Two?"] and ev.title.endswith("موضوع جديد") and ev.room.title == ev.title
    assert sudan(ev.starts_at).strftime("%H:%M") == "20:30" and svc.day_cards(ch)[("A2-B1", 2)].event.starts_at == other
    assert first_event(ch, "B1-B2").starts_at != ev.starts_at
    client.post(f"/admin/tower-cards/{card.id}", data={**form, "starts_at": ""})
    assert card.starts_at is None and sudan(ev.starts_at).strftime("%H:%M") == "20:00"


def test_weekly_cards_by_level(client, data, ch):
    url = f"/admin/tower-challenges/{ch.id}/week-card"
    assert client.get(url + "?week=2").status_code == 200
    client.post(url, data={"week": 1, "track": "B1-B2", "title_ar": "بطاقة للمتوسطات", "questions": "Q?"})
    client.post(url, data={"week": 1, "track": "", "title_ar": "بطاقة للجميع"})
    assert [c.title_ar for c in svc.week_cards(ch, 1, "A2-B1")] == ["بطاقة للجميع"]
    assert len(svc.week_cards(ch, 1, "B1-B2")) == 2
    ch.starts_on = svc.sudan_today()
    db.session.commit()
    add(client, ch, data["member"])
    publish(client, ch)
    card = TowerCard.query.filter_by(title_ar="بطاقة للجميع").one()
    page = client.get(f"/my-castle/challenge/{ch.id}?track=A2-B1").get_data(as_text=True)
    assert "بطاقة للجميع" in page and "بطاقة للمتوسطات" not in page
    day = svc.day_cards(ch)[("A2-B1", 1)]
    assert client.post(f"/admin/tower-cards/{day.id}/delete").status_code == 400
    client.post(f"/admin/tower-cards/{card.id}/delete")
    assert TowerCard.query.filter_by(kind="week").count() == 1


def test_seats_level_change_limit_and_removal(client, data, ch):
    ch.capacity = 1
    db.session.commit()
    add(client, ch, data["member"])
    add(client, ch, data["member2"])
    assert TowerSeat.query.count() == 1                      # the level is full
    add(client, ch, data["member"], "B1-B2")
    assert TowerSeat.query.count() == 1                      # one level each
    seat = TowerSeat.query.one()
    client.post(f"/admin/tower-seats/{seat.id}", data={"action": "track"})
    assert seat.track == "B1-B2"
    publish(client, ch)
    client.post(f"/admin/tower-seats/{seat.id}", data={"action": "remove"})
    assert TowerSeat.query.count() == 0
    client.post(f"/admin/tower-challenges/{ch.id}/delete")
    assert TowerChallenge.query.count() == 0 and TowerCard.query.count() == 0 and Event.query.count() == 0


def test_pages_open_in_both_languages(client, data, ch):
    add(client, ch, data["member"])
    publish(client, ch)
    card = TowerCard.query.first()
    for lang in ("en", "ar"):
        db.session.get(User, data["admin"]).preferred_language = lang
        db.session.commit()
        for url in ("/admin/tower-challenges", f"/admin/tower-challenges/{ch.id}", f"/admin/tower-cards/{card.id}",
                    f"/my-castle/challenge/{ch.id}"):
            html = client.get(url).get_data(as_text=True)
            assert "<h1" in html and not re.search(r"\btch\.[a-z_]+", html), url


# ---------------------------------------------------------------- many members: small rooms of three
def test_group_sizes_leave_nobody_alone():
    from app.tower_rooms import group_sizes
    assert [group_sizes(n) for n in (2, 5, 6, 7, 8, 9, 10, 11)] == [
        [2], [5], [3, 3], [4, 3], [4, 4], [3, 3, 3], [4, 3, 3], [4, 4, 3]]
    assert all(sum(group_sizes(n)) == n and set(group_sizes(n)) <= {3, 4} for n in range(6, 60))


def crowd(app, client, ch, n, started):
    """n members with seats, each with the session's room open. Returns (event, {user id: her client})."""
    from tests.conftest import make
    users = [make(f"c{i}@t.dev", "member", f"Girl {i}") for i in range(n)]
    db.session.flush()
    for u in users:
        ch.seats.append(TowerSeat(user_id=u.id, track="A2-B1"))
    db.session.commit()
    publish(client, ch)
    ev = first_event(ch)
    ev.starts_at = utcnow() - timedelta(minutes=started)
    db.session.commit()
    clients = {}
    for u in users:
        clients[u.id] = c = Fresh(app.test_client())
        login(c, u.email)
        assert c.get(f"/practice/room/{ev.room_id}").status_code == 200 or started >= 3
    return ev, clients


def poll(c, room_id):
    return c.get(f"/practice/room/{room_id}/messages").get_json().get("move")


def small_rooms(ev):
    db.session.expire_all()
    return {b.id: {m.user_id for m in b.members} for b in ev.room.breakouts}


def test_many_members_are_split_into_threes(app, client, data, ch):
    client = Fresh(client)
    ev, girls = crowd(app, client, ch, 7, started=1)
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 200        # the admin looks in: not counted, not moved
    assert [poll(c, ev.room_id) for c in girls.values()] == [None] * 7          # the first minutes together
    ev.starts_at = utcnow() - timedelta(minutes=4)
    db.session.commit()
    moves = {uid: poll(c, ev.room_id) for uid, c in girls.items()}
    rooms = small_rooms(ev)
    assert sorted(len(v) for v in rooms.values()) == [3, 4]
    assert all(moves[uid] == f"/practice/room/{rid}" for rid, ids in rooms.items() for uid in ids)
    assert poll(client, ev.room_id) is None
    for uid, c in girls.items():
        page = c.get(moves[uid])
        assert page.status_code == 200 and "What is the first thing you do in the morning?" in page.get_data(as_text=True)
        assert poll(c, moves[uid].rsplit("/", 1)[1]) is None                    # settled
    assert not [m for m in ev.room.members if m.user_id in girls]

    # a late member goes to the smaller room; opening the main room again brings a member back to hers
    late = db.session.get(User, data["member"])
    ch.seats.append(TowerSeat(user_id=late.id, track="A2-B1"))
    db.session.commit()
    c = Fresh(app.test_client())
    login(c, "member@t.dev")
    assert c.get(f"/practice/room/{ev.room_id}").status_code == 302
    assert sorted(len(v) for v in small_rooms(ev).values()) == [4, 4]
    uid = next(iter(girls))
    assert girls[uid].get(f"/practice/room/{ev.room_id}").location.endswith(moves[uid])


def test_a_member_left_alone_joins_another_room(app, client, data, ch):
    ev, girls = crowd(app, client, ch, 6, started=1)
    ev.starts_at = utcnow() - timedelta(minutes=4)
    db.session.commit()
    moves = {uid: poll(c, ev.room_id) for uid, c in girls.items()}
    for uid, c in girls.items():
        c.get(moves[uid])
    (a, in_a), (b, in_b) = sorted(small_rooms(ev).items())
    from app.models import RoomMember
    gone = utcnow() - timedelta(minutes=3)
    def leave(room_id, ids):
        RoomMember.query.filter(RoomMember.room_id == room_id, RoomMember.user_id.in_(ids)).update({"last_seen": gone})
        db.session.commit()
    stay_a, stay_b = sorted(in_a)[0], sorted(in_b)[0]
    leave(a, in_a - {stay_a})
    leave(b, in_b - {stay_b})
    assert poll(girls[stay_a], a) is None                    # two left alone: only one of them moves
    assert poll(girls[stay_b], b) == f"/practice/room/{a}"
    girls[stay_b].get(f"/practice/room/{a}")
    assert poll(girls[stay_a], a) is None and poll(girls[stay_b], a) is None


def test_few_members_stay_together(app, client, data, ch):
    ev, girls = crowd(app, client, ch, 5, started=4)
    assert [poll(c, ev.room_id) for c in girls.values()] == [None] * 5 and not small_rooms(ev)


# ---------------------------------------------------------------- ten more minutes, once, when they want it
def test_session_is_extended_once_when_most_of_them_ask(app, client, data, ch):
    ev, girls = crowd(app, client, ch, 3, started=5)
    room, (a, b, c) = ev.room, girls.values()
    room.ends_at = ev.starts_at + timedelta(minutes=25)
    db.session.commit()
    client = Fresh(client)
    client.get(f"/practice/room/{room.id}")

    def note(who):
        return who.get(f"/practice/room/{room.id}/messages").get_json()["extend"]

    def ask(who):
        return who.post(f"/practice/room/{room.id}/extend-call", json={"extra": 0}).get_json()["extend"]
    assert note(a) is None and ask(a) is None                    # too early: 20 minutes are left
    ev.starts_at -= timedelta(minutes=12)
    room.ends_at = end = ev.starts_at + timedelta(minutes=25)
    db.session.commit()
    assert note(a)["can"] and not note(client)["can"]            # the members decide, not the team
    assert client.post(f"/practice/room/{room.id}/extend").status_code == 403
    ask(client)
    assert not ask(a)["can"] and not ask(a)["can"]               # her second press is not a second vote
    db.session.expire_all()
    assert room.ends_at == end and "1" in note(b)["text"] and note(b)["can"]
    assert ask(b)["extra"] == 1
    db.session.expire_all()
    assert room.ends_at == end + timedelta(minutes=10) and room.extended
    ask(c)
    db.session.expire_all()
    assert room.ends_at == end + timedelta(minutes=10) and not note(c)["can"]      # one time only


def test_each_small_room_extends_for_itself(app, client, data, ch):
    ev, girls = crowd(app, client, ch, 6, started=1)
    ev.starts_at = utcnow() - timedelta(minutes=4)
    db.session.commit()
    moves = {uid: poll(c, ev.room_id) for uid, c in girls.items()}
    end = utcnow() + timedelta(minutes=5)
    for r in [ev.room] + ev.room.breakouts:
        r.ends_at = end
    db.session.commit()
    first = moves[next(iter(girls))]
    for uid, c in girls.items():
        c.get(moves[uid])
        if moves[uid] == first:
            c.post(first + "/extend-call", json={"extra": 0})
    db.session.expire_all()
    ends = {f"/practice/room/{b.id}": b.ends_at for b in ev.room.breakouts}
    assert ends.pop(first) == end + timedelta(minutes=10) == ev.room.ends_at and list(ends.values()) == [end]
