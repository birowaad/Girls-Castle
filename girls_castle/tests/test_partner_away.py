"""Partner call when a partner does not come: "your partner is waiting", and joining another pair of the same day."""
from datetime import datetime, timedelta

import pytest
from flask import g

from app.courses import partner_away as pa
from app.courses.partners import my_pair, pairs_for, sweep
from app.extensions import db
from app.models import (Enrollment, LessonProgress, Notification, PartnerMove, PartnerPair, PracticeRoom, RoomMember,
                        TaskNudge, User, VoiceSession)
from app.models.base import utcnow
from app.telegram import bot
from tests.conftest import login, make
from tests.test_partners import SAT, _plan, _setup


@pytest.fixture
def tg(app, monkeypatch):
    app.config.update(TELEGRAM_BOT_TOKEN="123:ABC", TELEGRAM_BOT_USERNAME="GirlsCastleBot", SITE_URL="https://castle.example",
                      TELEGRAM_SYNC=True)
    sent = []
    monkeypatch.setattr(bot, "call", lambda method, payload, timeout=8: sent.append(payload) or {"ok": True})
    monkeypatch.setattr("app.telegram.task_nudges.WAKING", (0, 24))
    return sent


def day(app, client, data, students):
    """A partner-call day with this many students, each with Telegram. Returns (program, batch, lesson, pairs)."""
    p, b, _m3 = _setup(app, data)
    for n in range(4, students + 1):
        m = make(f"member{n}@t.dev", "member", f"Student{n} Member")
        db.session.flush()
        db.session.add(Enrollment(user_id=m.id, batch_id=b.id, status="active"))
    db.session.commit()
    for e in Enrollment.query.filter_by(batch_id=b.id):
        db.session.get(User, e.user_id).profile.telegram_chat_id = str(1000 + e.user_id)
    db.session.commit()
    calls, _live = _plan(client, p, b)
    pairs = pairs_for(calls[SAT], b)
    db.session.commit()
    return p, b, calls[SAT], pairs


def as_user(client, uid):
    client.post("/auth/logout")
    g.pop("lang", None)
    login(client, db.session.get(User, uid).email)


def enter(client, uid, ls):
    as_user(client, uid)
    return client.get(f"/courses/lesson/{ls.id}/partner-room", follow_redirects=True).get_data(as_text=True)


def press(client, uid, ls):
    as_user(client, uid)
    return client.post(f"/courses/lesson/{ls.id}/partner-absent", headers={"Accept": "application/json"}).get_json()


def later(minutes=6):
    """Let time pass since the messages, and everyone's last look at a room."""
    for n in TaskNudge.query.filter_by(kind="partner"):
        n.sent_at -= timedelta(minutes=minutes)
    for m in RoomMember.query:
        m.last_seen -= timedelta(minutes=minutes)
    for m in PartnerMove.query.filter(PartnerMove.moved_at.isnot(None)):
        m.moved_at -= timedelta(minutes=minutes)
    db.session.commit()


def back(uid, ls, b):
    """She still has the room page open."""
    RoomMember.query.filter_by(user_id=uid, room_id=my_pair(uid, ls, b).room_id).one().last_seen = utcnow()
    db.session.commit()


def keys(uid):
    return [n.message_key for n in Notification.query.filter_by(user_id=uid) if n.message_key.startswith("notif.partner")]


def test_partner_is_told_once_and_not_again_too_soon(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 4)
    a, c = pairs[0].ids()
    html = enter(client, a, ls)
    assert keys(c) == ["notif.partner_waiting"] and keys(a) == []
    assert [m["chat_id"] for m in tg] == [str(1000 + c)]
    assert tg[0]["reply_markup"]["inline_keyboard"][0][0]["url"] == f"https://castle.example/courses/lesson/{ls.id}/partner-room"
    assert "data-partner" in html
    client.get(f"/practice/room/{pairs[0].room_id}")            # a refresh is not another message
    assert len(tg) == 1
    for _ in range(4):                                             # she tries all day: two messages at most
        later(130)
        enter(client, a, ls)
    assert len(tg) == 2 and len(keys(c)) == 2
    enter(client, c, ls)                                           # she comes; the one already there gets nothing
    assert keys(a) == [] and len(tg) == 2


def test_no_message_when_finished_or_switched_off_or_at_night(app, client, data, tg, monkeypatch):
    _p, b, ls, pairs = day(app, client, data, 6)
    a, c = pairs[0].ids()
    db.session.add(LessonProgress(user_id=c, lesson_id=ls.id, status="completed", completed_at=utcnow()))
    d, e = pairs[1].ids()
    db.session.get(User, e).profile.task_reminders = False
    db.session.commit()
    enter(client, a, ls)
    assert keys(c) == [] and pa.state(a, ls, my_pair(a, ls, b))["kind"] == "finished"
    enter(client, d, ls)
    assert keys(e) == ["notif.partner_waiting"] and tg == []      # on the site only
    monkeypatch.setattr("app.telegram.task_nudges.WAKING", (0, 0))
    f, h = pairs[2].ids()
    enter(client, f, ls)
    assert keys(h) == ["notif.partner_waiting"] and tg == []


def test_joins_a_pair_and_her_minutes_count(app, client, data, tg):
    p, b, ls, pairs = day(app, client, data, 4)
    (a, c), (d, e) = pairs[0].ids(), pairs[1].ids()
    assert press(client, a, ls)["url"] is None                     # she has not even opened the room
    enter(client, a, ls)
    assert press(client, a, ls)["url"] is None and PartnerMove.query.count() == 0      # five minutes for her partner
    first = my_pair(a, ls, b).room_id
    db.session.add(VoiceSession(user_id=a, room_id=first, sid="a1", seconds=4 * 60))   # they had started, then she dropped
    db.session.commit()
    later()
    enter(client, d, ls)
    enter(client, e, ls)
    back_url = press(client, a, ls)["url"]
    room = my_pair(d, ls, b).room_id
    assert back_url == f"/practice/room/{room}" and sorted(my_pair(d, ls, b).ids()) == sorted([a, d, e])
    assert db.session.get(PracticeRoom, room).capacity == 3
    assert client.get(back_url).status_code == 200                 # still signed in as her
    assert client.get(f"/practice/room/{first}").status_code == 302
    assert keys(c) == ["notif.partner_waiting", "notif.partner_moved"] and "notif.partner_joined" in keys(d)
    db.session.add(VoiceSession(user_id=a, room_id=room, sid="a2", seconds=6 * 60 + 5))
    db.session.commit()
    sweep()
    assert LessonProgress.query.filter_by(user_id=a, lesson_id=ls.id).one().status == "completed"   # 4 + 6 of 10
    assert LessonProgress.query.filter_by(user_id=c, lesson_id=ls.id).first() is None
    # the absent one comes later: nobody to wait for, she joins the same call at once, and the first pair is empty
    assert pa.state(c, ls, my_pair(c, ls, b))["kind"] == "alone"
    as_user(client, c)
    assert "partner-absent" in client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    back(d, ls, b)
    r = client.post(f"/courses/lesson/{ls.id}/partner-absent")
    assert r.headers["Location"].endswith(f"/practice/room/{room}")
    assert db.session.get(PartnerPair, pairs[0].id).ids() == [] and len(my_pair(c, ls, b).ids()) == 4
    as_user(client, data["trainer"]) if "trainer" in data else (client.post("/auth/logout"), login(client, "trainer@t.dev"))
    html = client.get(f"/admin/programs/{p.id}/partners?lesson={ls.id}").get_data(as_text=True)
    assert 'id="pp-away"' in html and html.count('<article class="panel">') == 1
    # a student confirmed afterwards is never put alone into the empty pair
    new = make("late@t.dev", "member", "Late Member")
    db.session.flush()
    db.session.add(Enrollment(user_id=new.id, batch_id=b.id, status="active"))
    db.session.commit()
    assert len(my_pair(new.id, ls, b).ids()) > 1


def test_trio(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 5)
    trio, pair = sorted(pairs, key=lambda x: -len(x.ids()))
    x, y, z = trio.ids()
    enter(client, x, ls)
    assert keys(y) == keys(z) == ["notif.partner_waiting"]
    enter(client, y, ls)
    later()
    back(x, ls, b), back(y, ls, b)
    assert pa.state(x, ls, trio)["kind"] == "trio" and press(client, x, ls)["url"] is None   # two are enough
    # only one of the three came: she moves, the other two are still a pair and are not told anything more
    later()
    back(x, ls, b)
    d = pair.ids()[0]
    enter(client, d, ls)
    assert press(client, x, ls)["url"]
    assert sorted(db.session.get(PartnerPair, trio.id).ids()) == sorted([y, z])
    assert "notif.partner_moved" not in keys(y) + keys(z)


def test_nobody_is_there_then_someone_comes(app, client, data, tg):
    p, b, ls, pairs = day(app, client, data, 4)
    (a, c), (d, e) = pairs[0].ids(), pairs[1].ids()
    enter(client, a, ls)
    later()
    res = press(client, a, ls)
    assert res["url"] is None and res["text"]
    press(client, a, ls)
    trainer = b.instructor.user_id
    assert keys(trainer) == ["notif.partner_none"] and PartnerMove.query.count() == 1      # told once
    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    html = client.get(f"/admin/programs/{p.id}/partners?lesson={ls.id}").get_data(as_text=True)
    assert html.count("chip chip-wait") == 2                      # one looking for a pair, one absent
    enter(client, d, ls)                                           # someone opens a room: she hears about it
    assert keys(a) == ["notif.partner_open"]
    assert press(client, a, ls)["url"] == f"/practice/room/{my_pair(d, ls, b).room_id}"
    move = PartnerMove.query.one()
    assert move.to_pair_id == my_pair(d, ls, b).id and move.absent() == [c]


def test_two_left_alone_meet_before_a_running_call(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 6)
    (a, _), (d, e), (f, _) = (x.ids() for x in pairs)
    enter(client, a, ls), enter(client, f, ls)
    later()
    enter(client, d, ls), enter(client, e, ls)
    back(a, ls, b), back(f, ls, b)
    assert press(client, a, ls)["url"] == f"/practice/room/{my_pair(f, ls, b).room_id}"
    # the other one presses at the same moment: she is told someone is on her way, they do not swap places
    assert press(client, f, ls)["url"] is None and a in my_pair(f, ls, b).ids()


def test_full_groups_closed_task_and_finished_student(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 4)
    (a, c), (d, e) = pairs[0].ids(), pairs[1].ids()
    enter(client, a, ls)
    later()
    enter(client, d, ls)
    pairs[1].user_ids += ",9998,9999"
    db.session.commit()
    assert press(client, a, ls)["url"] is None
    pairs[1].user_ids = f"{d},{e}"
    db.session.add(LessonProgress(user_id=a, lesson_id=ls.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    assert press(client, a, ls)["url"] is None
    LessonProgress.query.delete()
    ls.publish_at, ls.due_at = utcnow() - timedelta(days=30), utcnow() - timedelta(days=29)
    db.session.commit()
    assert press(client, a, ls)["url"] is None and a in my_pair_ids(pairs[0])


def my_pair_ids(pair):
    return db.session.get(PartnerPair, pair.id).ids()


def test_room_page_follows_what_happens(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 4)
    a, c = pairs[0].ids()
    enter(client, a, ls)
    url = f"/practice/room/{my_pair(a, ls, b).room_id}/messages"
    st = client.get(url).get_json()["partner"]
    assert st["text"] and not st["can"]
    later()
    back(a, ls, b)
    assert client.get(url).get_json()["partner"]["can"]
    enter(client, c, ls)
    assert client.get(url).get_json()["partner"] == {"text": "", "can": False}


def test_daily_limit_of_task_messages_is_untouched(app, client, data, tg):
    from app.telegram import task_nudges as tn
    _p, b, ls, pairs = day(app, client, data, 4)
    a, c = pairs[0].ids()
    now = datetime(2027, 1, 12, 9)
    for n in range(4):
        db.session.add(TaskNudge(user_id=c, day=now.date(), kind="partner", key=f"x{n}", sent_at=now))
    db.session.commit()
    seen = [(n.kind, n.key, n.day, n.sent_at) for n in TaskNudge.query.filter_by(user_id=c)]
    t = tn.Task(ls.id, "أ", "A", "partner", "task", now - timedelta(hours=1), None, None, None, b.id, _p.id, _p.slug)
    db.session.get(User, c).last_seen_at = now
    with app.test_request_context():
        assert tn._nudge(c, [t], {}, seen, {}, [], False, now)


# ---------------------------------------------------------------- how long the call lasts
def talk(client, uid, ls):
    """She opens the room and joins the voice call."""
    html = enter(client, uid, ls)
    room = PartnerPair.query.filter_by(lesson_id=ls.id).filter(PartnerPair.room_id.isnot(None))
    room_id = next(p.room_id for p in room if uid in p.ids())
    assert client.post(f"/practice/room/{room_id}/voice/join").status_code == 200
    client.get(f"/practice/room/{room_id}/messages")
    return db.session.get(PracticeRoom, room_id), html


def test_call_length_rule():
    from app.courses.partners import call_minutes
    assert [call_minutes(k, 10) for k in (1, 2, 3, 4)] == [30, 30, 40, 50]
    assert call_minutes(2, 40) == 45 and call_minutes(3, 40) == 85        # never shorter than what the task asks


def test_clock_starts_with_two_and_grows_when_one_joins(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 4)
    (a, _), (d, e) = pairs[0].ids(), pairs[1].ids()
    enter(client, a, ls)
    later()
    room, _html = talk(client, d, ls)
    assert room.ends_at is None                                     # waiting alone costs nothing
    room, _html = talk(client, e, ls)
    assert room.duration_minutes == 30 and 29 * 60 < room.seconds_left() <= 30 * 60
    end = room.ends_at
    assert press(client, a, ls)["url"]
    room = db.session.get(PracticeRoom, room.id)
    assert room.duration_minutes == 40 and room.ends_at == end + timedelta(minutes=10)


def test_after_the_time_is_up(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 4)
    d, e = pairs[1].ids()
    talk(client, d, ls)
    room, _html = talk(client, e, ls)
    room.ends_at = utcnow() - timedelta(minutes=1)
    db.session.add(LessonProgress(user_id=d, lesson_id=ls.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    client.get(f"/practice/room/{room.id}/messages")
    assert not db.session.get(PracticeRoom, room.id).is_open
    enter(client, e, ls)                                           # her minutes are not complete: they may try again
    room = db.session.get(PracticeRoom, room.id)
    assert room.is_open and room.ends_at is None
    room.ends_at, room.is_open = utcnow() - timedelta(minutes=1), False
    db.session.add(LessonProgress(user_id=e, lesson_id=ls.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    r = client.get(f"/courses/lesson/{ls.id}/partner-room")
    assert r.headers["Location"].endswith(f"/courses/lesson/{ls.id}") and not db.session.get(PracticeRoom, room.id).is_open


def extend(client, room, seen):
    return client.post(f"/practice/room/{room.id}/extend-call", json={"extra": seen})


def test_either_partner_extends_the_call(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 4)
    (a, _), (d, e) = pairs[0].ids(), pairs[1].ids()
    enter(client, a, ls)
    later()
    room, _html = talk(client, d, ls)
    assert client.get(f"/practice/room/{room.id}/messages").get_json()["extend"] is None      # no clock yet
    assert extend(client, room, 0).get_json()["extend"] is None
    room, _html = talk(client, e, ls)
    end = room.ends_at
    r = extend(client, room, 0).get_json()
    assert r["extend"]["extra"] == 10 and r["extend"]["can"] and 39 * 60 < r["left"] <= 40 * 60
    as_user(client, d)                                             # the other one sees who did it, and has the button too
    note = client.get(f"/practice/room/{room.id}/messages").get_json()["extend"]
    assert db.session.get(User, e).first_name in note["text"] and "40" in note["text"] and note["can"]
    assert extend(client, room, 0).get_json()["extend"]["extra"] == 10         # both pressed together: added once
    as_user(client, a)                                             # not her call
    assert extend(client, room, 10).status_code == 403
    assert press(client, a, ls)["url"]                             # she joins: her ten minutes come on top
    room = db.session.get(PracticeRoom, room.id)
    assert room.duration_minutes == 50 and room.ends_at == end + timedelta(minutes=20)
    assert extend(client, room, 10).get_json()["extend"]["extra"] == 20
    last = extend(client, room, 20).get_json()["extend"]
    assert last["extra"] == 30 and not last["can"]
    assert extend(client, room, 30).get_json()["extend"]["extra"] == 30        # three times at most
    assert db.session.get(PracticeRoom, room.id).duration_minutes == 70


def test_extension_ends_with_the_call(app, client, data, tg):
    _p, b, ls, pairs = day(app, client, data, 4)
    d, e = pairs[1].ids()
    talk(client, d, ls)
    room, _html = talk(client, e, ls)
    extend(client, room, 0)
    room = db.session.get(PracticeRoom, room.id)
    room.ends_at = utcnow() - timedelta(seconds=1)
    db.session.commit()
    extend(client, room, 10)                                       # too late
    client.get(f"/practice/room/{room.id}/messages")
    assert not db.session.get(PracticeRoom, room.id).is_open
    enter(client, d, ls)                                           # a new try starts again from the usual length
    room, _html = talk(client, e, ls)
    assert room.duration_minutes == 30 and my_pair(e, ls, b).extra_minutes == 0


def test_only_partner_calls_have_it(app, client, data):
    room = PracticeRoom(title="Open", host_id=data["member"], duration_minutes=20, ends_at=utcnow() + timedelta(minutes=9))
    db.session.add(room)
    db.session.commit()
    as_user(client, data["member"])
    assert extend(client, room, 0).status_code == 404
    assert client.get(f"/practice/room/{room.id}/messages").get_json()["extend"] is None
