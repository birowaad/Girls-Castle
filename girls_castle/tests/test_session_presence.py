"""Her session time runs from her first entry: leaving and coming back, or a frozen network, does not lose it."""
import importlib.util
import pathlib
from collections import namedtuple
from datetime import datetime, timedelta

import pytest

from app.extensions import db
from app.journey import practice_time, SESSION_MAX
from app.models import User, VoicePeer, VoiceSession
from tests.conftest import login
from tests.test_voice import Fresh, _room


class Call:
    """Two members in a room, on a clock the test moves."""
    def __init__(self, app, data, monkeypatch):
        self.now = datetime(2026, 12, 21, 12, 0)
        for mod in ("app.journey", "app.practice.routes", "app.models.practice"):
            monkeypatch.setattr(mod + ".utcnow", lambda: self.now)
        self.room, self.uid = _room(data), data["member"]
        self.a, self.b = Fresh(app.test_client()), Fresh(app.test_client())
        login(self.a, "member@t.dev"); login(self.b, "member2@t.dev")
        self.sid = {}

    def url(self, path, room=None):
        return f"/practice/room/{(room or self.room).id}/{path}"

    def join(self, c, room=None):
        self.sid[c, (room or self.room).id] = c.post(self.url("voice/join", room)).get_json()["sid"]

    def poll(self, c, room=None):
        return c.get(self.url("voice/poll?sid=" + self.sid[c, (room or self.room).id], room)).get_json()

    def talk(self, minutes, who=None, room=None):
        """Everyone in the call polls every 15 seconds."""
        for _ in range(int(minutes * 4)):
            self.now += timedelta(seconds=15)
            last = [self.poll(c, room) for c in who or (self.a, self.b)]
        return last[0]["talk_seconds"]

    def leave(self, c):
        return c.post(self.url("voice/leave"), json={"sid": self.sid[c, self.room.id]}).get_json()

    def wait(self, minutes):
        self.now += timedelta(minutes=minutes)

    def total(self):
        db.session.expire_all()
        return practice_time(db.session.get(User, self.uid))["total"]


@pytest.fixture()
def call(app, data, monkeypatch):
    c = Call(app, data, monkeypatch)
    c.join(c.a); c.join(c.b)
    return c


def test_leaving_and_coming_back_several_times_counts_from_the_first_entry(call):
    call.talk(8); assert call.leave(call.a)["added"] == 8
    call.talk(3, [call.b]); call.join(call.a)
    call.talk(6); call.leave(call.a)
    call.talk(2, [call.b]); call.join(call.a)
    seen = call.talk(5)
    res = call.leave(call.a)
    assert 23 * 60 <= seen <= 24 * 60 and res["added"] == res["total"] == call.total() == 24
    assert "+24" in call.a.get("/practice/well-done").get_data(as_text=True)
    assert VoiceSession.query.filter_by(user_id=call.uid).count() == 1
    call.wait(60); assert call.total() == 24          # nothing after her last moment


def test_the_one_who_waited_keeps_her_time_too(call, data):
    call.talk(8); call.leave(call.a)
    call.talk(4, [call.b]); call.join(call.a); call.talk(8)
    db.session.expire_all()
    assert practice_time(db.session.get(User, data["member2"]))["total"] == 20


def test_frozen_network_without_leaving_counts(call):
    call.talk(10); call.wait(4)
    call.talk(1)                                       # the same connection answers again
    assert call.total() == 15
    call.wait(3); call.join(call.a); call.join(call.b)  # joins again by itself, no "leave" was sent
    call.talk(10)
    assert call.total() == 28


def test_long_absence_is_not_counted_but_earlier_minutes_stay(call):
    call.talk(12); call.leave(call.a)
    call.talk(25, [call.b]); call.join(call.a)
    assert call.talk(5) == pytest.approx(17 * 60, abs=30)   # the live counter does not restart
    res = call.leave(call.a)
    assert res["added"] == res["total"] == 17


def test_absences_never_exceed_the_time_she_was_connected(call):
    call.talk(1)
    for _ in range(3):                                 # looks in for half a minute, every nine minutes
        call.leave(call.a); call.talk(9, [call.b]); call.join(call.a); call.talk(0.5)
    assert call.total() <= 4                           # 28 minutes away, but connected for less than 3
    call.talk(30)                                      # then stays: present most of the time, so all of it counts
    assert call.total() == 59


def test_nobody_else_there_counts_nothing(app, data, monkeypatch):
    c = Call(app, data, monkeypatch)
    c.join(c.a); c.talk(5, [c.a]); c.leave(c.a); c.wait(2); c.join(c.a); c.talk(5, [c.a])
    assert c.leave(c.a)["added"] == 0 and c.total() == 0


def test_time_in_another_room_is_not_counted_twice(call, data):
    other = _room(data)
    call.talk(10); call.leave(call.a); call.leave(call.b)
    call.join(call.a, other); call.join(call.b, other); call.talk(6, room=other)
    call.join(call.a); call.join(call.b); call.talk(4)
    assert call.total() == 20
    # two tabs in two rooms at the same time: the clock runs once
    call.join(call.a, other); call.join(call.b, other)
    for _ in range(10 * 4):
        call.now += timedelta(seconds=15)
        for r in (call.room, other):
            call.poll(call.a, r); call.poll(call.b, r)
    assert call.total() == 30


def test_a_second_tab_replaces_the_first_and_a_late_leave_changes_nothing(call):
    call.talk(5); old = call.sid[call.a, call.room.id]
    call.join(call.a); call.talk(5)
    res = call.a.post(call.url("voice/leave"), json={"sid": old}).get_json()
    assert res["added"] == 0 and "summary_url" not in res
    assert VoicePeer.query.filter_by(user_id=call.uid).count() == 1 and call.total() == 10


def test_the_cap_still_holds_with_absences(call):
    call.talk(1)
    row = VoiceSession.query.filter_by(user_id=call.uid).one()
    row.seconds = SESSION_MAX - 60; db.session.commit()
    call.wait(8); call.talk(3)
    assert db.session.get(VoiceSession, row.id).seconds == SESSION_MAX


def test_past_sessions_are_corrected():
    path = next(pathlib.Path(__file__).parents[1].glob("migrations/versions/f2b7d4a9c1e6*.py"))
    spec = importlib.util.spec_from_file_location("m", path); m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    Row = namedtuple("Row", "id user_id room_id started_at last_beat seconds")
    t = lambda n: datetime(2026, 12, 20, 12) + timedelta(minutes=n)
    rows = [Row(1, 1, 7, t(0), t(10), 600), Row(2, 1, 7, t(13), t(20), 420), Row(3, 1, 7, t(24), t(30), 360),
            Row(4, 1, 7, t(60), t(70), 600),                                       # back after half an hour
            Row(5, 2, 7, t(0), t(1), 60), Row(6, 2, 7, t(10), t(11), 60),           # hardly there
            Row(7, 3, 7, t(0), t(10), 600), Row(8, 3, 8, t(11), t(16), 300), Row(9, 3, 7, t(17), t(20), 180),
            Row(10, 4, 7, t(0), t(10), 600), Row(11, 4, 7, t(12), t(20), 0)]       # nobody there the second time
    assert m.past_absences(rows) == {3: (420, 420), 6: (540, 120)}
