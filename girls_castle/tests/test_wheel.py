"""The question wheel: topics that choose themselves once or twice a week, graded questions inside the rooms, the same question for a room, fair turns,
and events divided into equal small rooms."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.models import Event, PracticeRoom, QuestionTopic, RoomMember, RoomSpin, TopicSlot, User, WheelQuestion
from app.models.base import utcnow
from app.tower_rooms import event_sizes
from app.wheel import service as svc
from app.wheel.bank import KINDS, LEVELS, TOPICS
from tests.conftest import login, make
from tests.test_voice import Fresh


@pytest.fixture
def topic(app, data):
    svc.load_bank()
    x = QuestionTopic.query.order_by(QuestionTopic.id).first()
    svc.set_slot(svc.today(), x)
    db.session.commit()
    return x


def as_(app, email):
    c = Fresh(app.test_client())
    login(c, email)
    return c


def event(host, n, starts=-4, **kw):
    """A conversation event that started 4 minutes ago with n members in its room."""
    room = PracticeRoom(title="Talk", capacity=30, host_id=host, ends_at=utcnow() + timedelta(minutes=40), duration_minutes=30)
    db.session.add(room)
    db.session.flush()
    ev = Event(title="Talk", starts_at=utcnow() + timedelta(minutes=starts), duration_minutes=30, capacity=30, created_by_id=host,
               room_id=room.id, **kw)
    db.session.add(ev)
    for i in range(n):
        u = make(f"m{i}@t.dev", "member", f"Member {i}")
        db.session.flush()
        db.session.add(RoomMember(room_id=room.id, user_id=u.id, last_seen=utcnow()))
    db.session.commit()
    return ev


def sizes(ev):
    return sorted(len(b.members) for b in ev.room.breakouts)


def test_bank_has_every_kind_at_every_level(topic):
    assert len(TOPICS) == QuestionTopic.query.count() == 8
    for x in QuestionTopic.query:
        assert {(q.kind, q.level) for q in x.questions} == {(k, lv) for k in KINDS for lv in LEVELS}
        assert all(q.text_en and q.text_ar for q in x.questions)
    svc.load_bank()
    assert QuestionTopic.query.count() == 8


def test_topics_choose_themselves_and_the_team_can_change_them(app, data, client, monkeypatch):
    login(client, "admin@t.dev")
    assert client.get("/admin/questions").status_code == 200
    start = svc.today()
    rows = lambda: TopicSlot.query.order_by(TopicSlot.starts_on).all()       # noqa: E731
    slots = rows()
    assert slots[0].starts_on == start and len(slots) == 9
    assert {s.starts_on.weekday() for s in slots[1:]} == {6, 2}               # twice a week, four weeks ahead
    svc.slot_now()
    assert len(rows()) == 9
    client.post("/admin/questions", data={"action": "slot", "starts_on": slots[1].starts_on.isoformat(), "topic_id": slots[5].topic_id})
    db.session.expire_all()
    assert len(rows()) == 9 and slots[1].topic_id == slots[5].topic_id
    client.post("/admin/questions", data={"action": "slot", "starts_on": (start - timedelta(days=3)).isoformat(), "topic_id": slots[0].topic_id})
    assert len(rows()) == 9                                                  # not in the past
    client.post("/admin/questions", data={"action": "unslot", "slot_id": slots[2].id})
    assert client.get("/admin/questions").status_code == 200 and len(rows()) == 8    # a deleted day stays empty
    first = rows()[0].topic_id
    client.post("/admin/questions", data={"action": "days", "day1": "5", "day2": ""})
    db.session.expire_all()
    assert rows()[0].topic_id == first and {s.starts_on.weekday() for s in rows()[1:]} == {5} and len(rows()) == 5
    monkeypatch.setattr(svc, "today", lambda: start + timedelta(days=20))      # weeks later, nobody touched it
    svc.slot_now()
    assert rows()[-1].starts_on > start + timedelta(days=40)


def test_no_topic_comes_back_soon(app, data, monkeypatch):
    day = svc.today()
    for week in range(12):
        monkeypatch.setattr(svc, "today", lambda: day + timedelta(weeks=week))
        svc.slot_now()
    ids = [s.topic_id for s in TopicSlot.query.order_by(TopicSlot.starts_on)]
    assert len(ids) > 24 and len(set(ids)) > 5
    assert all(ids[i] not in ids[max(0, i - 4):i] for i in range(len(ids)))


def test_topic_changes_on_its_day_and_stays_until_the_next(app, topic, monkeypatch):
    second = QuestionTopic.query.order_by(QuestionTopic.id).offset(1).first()
    day = svc.today()
    svc.set_slot(day + timedelta(days=3), second)
    db.session.commit()
    assert svc.current_slot().topic_id == topic.id
    monkeypatch.setattr(svc, "today", lambda: day + timedelta(days=3))
    assert svc.current_slot().topic_id == second.id
    monkeypatch.setattr(svc, "today", lambda: day + timedelta(days=60))
    assert svc.current_slot().topic_id == second.id


def test_topic_line_on_the_pages_and_the_wheel_only_in_rooms(app, data):
    c = as_(app, "member@t.dev")
    svc.load_bank()
    a, b = QuestionTopic.query.order_by(QuestionTopic.id).limit(2)
    svc.set_slot(svc.today(), a)
    svc.set_slot(svc.today() + timedelta(days=7), b)
    db.session.commit()
    talk, lesson = event(data["trainer"], 0), Event(title="Lesson", event_type="study", starts_at=utcnow(), created_by_id=data["trainer"])
    db.session.add(lesson)
    db.session.commit()
    for url in ("/practice/", "/events/", f"/events/{talk.id}"):
        page = c.get(url).get_data(as_text=True)
        assert a.name_en in page and b.name_en in page and "data-wheel" not in page and 'href="/questions/' not in page
    assert "wheel-strip" not in c.get(f"/events/{lesson.id}").get_data(as_text=True)
    old = c.get("/questions/")
    assert old.status_code == 302 and old.headers["Location"].endswith("/practice/")
    assert c.get("/admin/questions").status_code in (302, 403)


def test_a_member_finds_the_wheel_without_the_administration(app, data):
    room = PracticeRoom(title="Talk", capacity=8, host_id=data["member"], duration_minutes=30, ends_at=utcnow() + timedelta(minutes=30))
    db.session.add(room)
    db.session.commit()
    assert not TopicSlot.query.count() and not QuestionTopic.query.count()     # nobody ever opened the admin page
    c = as_(app, "member@t.dev")
    assert "data-wheel " in c.get(f"/practice/room/{room.id}").get_data(as_text=True)
    assert c.post(f"/questions/room/{room.id}/spin", json={}).get_json()["wheel"]["en"]
    assert svc.current_slot().starts_on == svc.today()


def test_admin_edits_questions_and_keeps_every_level(app, topic, client):
    login(client, "admin@t.dev")
    url = f"/admin/questions/{topic.id}"
    client.post(url, data={"action": "save", "kind": "story", "level": "easy", "text_en": "Who called you today?", "text_ar": "من اتصل بكِ؟"})
    q = WheelQuestion.query.filter_by(text_en="Who called you today?").one()
    assert q.topic_id == topic.id and "Who called you today?" in client.get(url).get_data(as_text=True)
    client.post(url, data={"action": "save", "question_id": q.id, "kind": "nothing", "level": "easy", "text_en": "x"})
    assert db.session.get(WheelQuestion, q.id).kind == "story"
    for x in [x.id for x in topic.questions if x.level == "hard"]:
        client.post(url, data={"action": "delete", "question_id": x})
    db.session.expire_all()
    assert topic.count("hard") == 1                                           # the topic is in the schedule
    client.post("/admin/questions", data={"action": "topic", "name_ar": "جديد"})
    new = QuestionTopic.query.filter_by(name_ar="جديد").one()
    client.post("/admin/questions", data={"action": "slot", "starts_on": svc.today().isoformat(), "topic_id": new.id})
    assert svc.current_slot().topic_id == topic.id                            # no questions yet
    client.post(f"/admin/questions/{new.id}", data={"action": "delete_topic"})
    assert db.session.get(QuestionTopic, new.id) is None


def test_room_sees_one_question_and_turns_are_fair(app, data, topic, monkeypatch):
    monkeypatch.setattr(svc, "COOLDOWN", timedelta(0))
    a, b = as_(app, "member@t.dev"), as_(app, "member2@t.dev")
    a.post("/practice/new", data={"title": "Tea talk", "capacity": "4", "minutes": "30"})
    room = PracticeRoom.query.one()
    url = f"/questions/room/{room.id}/spin"
    assert b.post(url, json={}).status_code == 403                            # not in the room
    b.get(f"/practice/room/{room.id}")
    assert "data-wheel " in a.get(f"/practice/room/{room.id}").get_data(as_text=True)
    seen = [a.post(url, json={}).get_json()["wheel"] for _ in range(6)]
    assert b.get(f"/practice/room/{room.id}/messages").get_json()["wheel"] == seen[-1]
    assert [q["level"] for q in seen] == ["easy"] * 2 + ["medium"] * 2 + ["hard"] * 2
    assert all({seen[i]["uid"], seen[i + 1]["uid"]} == {data["member"], data["member2"]} for i in (0, 2, 4))
    assert len({q["en"] for q in seen}) == 6
    assert a.post(url, json={"level": "hard"}).get_json()["wheel"]["level"] == "hard"


def test_change_the_question_keeps_the_turn(app, data, topic, monkeypatch):
    monkeypatch.setattr(svc, "COOLDOWN", timedelta(0))
    a, b = as_(app, "member@t.dev"), as_(app, "member2@t.dev")
    a.post("/practice/new", data={"title": "Tea talk", "capacity": "4", "minutes": "30"})
    room = PracticeRoom.query.one()
    b.get(f"/practice/room/{room.id}")
    url = f"/questions/room/{room.id}/spin"
    one = a.post(url, json={}).get_json()["wheel"]
    if one["uid"] == data["member"]:
        assert b.post(url, json={"swap": True}).status_code == 403            # not her turn, not her room
    two = a.post(url, json={"swap": True}).get_json()["wheel"]                # the host may, too
    assert two["uid"] == one["uid"] and two["level"] == one["level"] and two["en"] != one["en"]
    assert a.post(url, json={}).get_json()["wheel"]["uid"] != one["uid"]


def test_two_presses_together_are_one_spin(app, data, topic):
    a = as_(app, "member@t.dev")
    a.post("/practice/new", data={"title": "Tea talk", "capacity": "4", "minutes": "30"})
    url = f"/questions/room/{PracticeRoom.query.one().id}/spin"
    assert a.post(url, json={}).get_json() == a.post(url, json={}).get_json()
    assert RoomSpin.query.count() == 1


def test_no_wheel_in_a_batch_event(app, data, topic):
    ev = event(data["trainer"], 0, batch_id=data["batch"])
    t = as_(app, "trainer@t.dev")
    assert "data-wheel" not in t.get(f"/practice/room/{ev.room_id}").get_data(as_text=True)
    assert t.post(f"/questions/room/{ev.room_id}/spin", json={}).status_code == 403


@pytest.mark.parametrize("n,size,rooms", [(8, 4, [4, 4]), (10, 4, [5, 5]), (9, 4, [3, 3, 3]), (12, 4, [4, 4, 4]), (7, 4, [4, 3]),
                                          (5, 4, [5]), (3, 4, [3]), (8, 3, [4, 4]), (6, 3, [3, 3]), (3, 2, [3]), (1, 4, [1]), (0, 4, [0])])
def test_equal_rooms(n, size, rooms):
    assert event_sizes(n, size) == rooms


def test_equal_rooms_never_differ_by_more_than_one():
    for size in svc.SPLIT_SIZES:
        for n in range(2, 51):
            got = event_sizes(n, size)
            assert sum(got) == n and max(got) - min(got) <= 1 and min(got) >= 2


def test_event_divides_members_equally_and_leaves_the_trainer(app, data):
    ev = event(data["trainer"], 10)
    trainer = as_(app, "trainer@t.dev")
    assert trainer.get(f"/practice/room/{ev.room_id}").status_code == 200
    first = as_(app, "m0@t.dev")
    small = first.get(f"/practice/room/{ev.room_id}/messages").get_json()["move"]
    assert small and first.get(small).status_code == 200
    db.session.expire_all()
    assert sizes(ev) == [5, 5]
    assert data["trainer"] not in [m.user_id for b in ev.room.breakouts for m in b.members]
    assert trainer.get(f"/practice/room/{ev.room_id}/messages").get_json()["move"] is None


@pytest.mark.parametrize("kw", [{"split_size": 0}, {"event_type": "study"}, {"starts": 2}, {"access": "paid"}])
def test_events_that_stay_together(app, data, kw):
    ev = event(data["trainer"], 8, **kw)
    m = next(x for x in ev.room.members)
    from app.tower_rooms import next_room
    assert next_room(ev.room, m.user) is None and not ev.room.breakouts


def test_event_size_and_default_can_be_changed(app, data, client):
    ev = event(data["trainer"], 6, event_type="study", split_size=2)
    from app.tower_rooms import next_room
    assert next_room(ev.room, ev.room.members[0].user) is not None
    db.session.expire_all()
    assert sizes(ev) == [2, 2, 2]
    login(client, "admin@t.dev")
    client.post("/admin/questions", data={"action": "split", "size": "0"})
    assert svc.split_size(Event(event_type="speaking", starts_at=utcnow(), creator=db.session.get(User, data["trainer"]))) == 0


def test_form_saves_the_room_size(app, data, client):
    login(client, "admin@t.dev")
    at = (utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    client.post("/events/new", data={"title": "Fair talk", "starts_at": at, "duration": "30", "split_size": "3"})
    ev = Event.query.filter_by(title="Fair talk").one()
    assert ev.split_size == 3 and 'name="split_size"' in client.get(f"/events/{ev.id}/edit").get_data(as_text=True)
    client.post(f"/events/{ev.id}/edit", data={"title": "Fair talk", "starts_at": at, "duration": "30", "split_size": ""})
    db.session.expire_all()
    assert ev.split_size is None


def test_manual_split_counts_only_who_is_here(app, data):
    ev = event(data["trainer"], 6, event_type="study")
    ev.room.members[0].last_seen = utcnow() - timedelta(minutes=10)
    db.session.commit()
    t = as_(app, "trainer@t.dev")
    t.get(f"/practice/room/{ev.room_id}")
    t.post(f"/practice/room/{ev.room_id}/split", data={"count": "2"})
    db.session.expire_all()
    assert sizes(ev) == [2, 3]
