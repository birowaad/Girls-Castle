"""Sessions only for paid-course students: the weekly times (Sudan), the choice on each event, and what others see."""
from datetime import datetime, timedelta

import pytest

from app.events.exclusive import DEFAULT_SLOTS, locked_for, paid_only, room_paid_only, save_slots, slots
from app.events.generate import generate
from app.extensions import db
from app.models import Challenge, Enrollment, Event, EventRSVP, EventTemplate, Notification, PracticeRoom, Program, User
from app.models.base import utcnow
from app.telegram.reminders import run_due_reminders
from tests.conftest import login

SATURDAY = datetime(2027, 1, 2, 17, 30)      # 7:30 pm in Sudan (UTC+2)
TUESDAY = datetime(2027, 1, 5, 16, 0)        # 6:00 pm in Sudan


@pytest.fixture(autouse=True)
def weekly_paid_times(no_weekly_paid_times, monkeypatch):
    """The real weekly times, which conftest.py turns off for every other test."""
    monkeypatch.setattr("app.events.exclusive.DEFAULT_SLOTS", DEFAULT_SLOTS)


def _event(data, starts=SATURDAY, host="admin", **kw):
    room = PracticeRoom(title="Live talk", host_id=data[host], capacity=8)
    db.session.add(room); db.session.flush()
    ev = Event(title="Live talk", starts_at=starts, created_by_id=data[host], room_id=room.id, **kw)
    db.session.add(ev); db.session.commit()
    return ev


def _seat(uid, batch_id, status="active"):
    db.session.add(Enrollment(user_id=uid, batch_id=batch_id, status=status)); db.session.commit()


@pytest.mark.parametrize("starts, kw, expected", [
    (SATURDAY, {}, True), (TUESDAY, {}, True),
    (SATURDAY + timedelta(minutes=30), {}, False), (SATURDAY + timedelta(days=1), {}, False),
    (SATURDAY, {"access": "all"}, False), (SATURDAY + timedelta(days=1), {"access": "paid"}, True)])
def test_weekly_times_and_choice_per_event(app, data, starts, kw, expected):
    assert paid_only(_event(data, starts, **kw)) is expected


def test_list_leaves_out_free_courses_and_ordinary_members_chats(app, data):
    free = Program(slug="phonetics", name_en="Phonetics", name_ar="صوتيات", tower=2)
    db.session.add(free); db.session.flush()
    assert not paid_only(_event(data, program_id=free.id))
    ev = _event(data, host="member")
    assert not paid_only(ev)
    _seat(data["member"], data["batch"])                 # a teacher or student with a confirmed seat hosts it
    db.session.expire_all()
    assert paid_only(ev)


@pytest.mark.parametrize("status, locked", [(None, True), ("pending", True), ("withdrawn", True), ("active", False), ("completed", False)])
def test_who_is_a_paid_student(app, data, status, locked):
    ev = _event(data)
    if status:
        _seat(data["member"], data["batch"], status)
    assert locked_for(ev, db.session.get(User, data["member"])) is locked
    assert not locked_for(ev, db.session.get(User, data["trainer"])) and not locked_for(ev, db.session.get(User, data["admin"]))


def test_ordinary_member_is_kept_out_everywhere(app, client, data):
    ev = _event(data, starts=utcnow() + timedelta(minutes=5), access="paid", is_public=True)
    login(client, "member@t.dev")
    client.get("/lang/ar")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert 'id="paid-only"' in page and "/programs/" in page and 'id="rsvp-form"' not in page
    assert f"/practice/room/{ev.room_id}\"" not in page
    client.post(f"/events/{ev.id}/rsvp", data={"action": "join"})
    assert EventRSVP.query.count() == 0
    r = client.get(f"/practice/room/{ev.room_id}")
    assert r.status_code == 302 and f"/events/{ev.id}#paid-only" in r.location
    assert client.post(f"/practice/room/{ev.room_id}/voice/join").status_code == 403
    assert client.get(f"/practice/room/{ev.room_id}/screen/state").status_code == 403
    assert client.get(f"/my-castle/events/{ev.id}.ics").status_code == 403
    rooms = client.get("/practice/").get_data(as_text=True)
    assert f"/practice/room/{ev.room_id}\"" not in rooms and f"/events/{ev.id}#paid-only" in rooms
    assert client.get("/events/").status_code == 200
    assert "Live talk" not in client.get("/castle-now").get_data(as_text=True) + client.get("/my-castle/").get_data(as_text=True)


def test_booked_earlier_she_can_only_cancel(app, client, data):
    ev = _event(data, starts=utcnow() + timedelta(minutes=5), access="paid")
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["member"])); db.session.commit()
    login(client, "member@t.dev")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert 'value="cancel"' in page and 'id="paid-only"' in page and 'id="add-calendar"' not in page
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 302
    client.post(f"/events/{ev.id}/rsvp", data={"action": "cancel"})
    assert EventRSVP.query.count() == 0


def test_paid_student_enters_even_without_membership(app, client, data):
    ev = _event(data, starts=utcnow() + timedelta(minutes=5), access="paid")
    u = db.session.get(User, data["member"])
    u.membership_status, u.trial_ends_at = "guest", utcnow() - timedelta(days=1)
    _seat(data["member"], data["batch"], "pending")
    login(client, "member@t.dev")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert "ev-paid-wait" in page                          # her payment is being checked: no invitation to buy again
    Enrollment.query.one().status = "active"; db.session.commit()
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert 'id="paid-only"' not in page and 'id="rsvp-form"' in page
    client.post(f"/events/{ev.id}/rsvp", data={"action": "join"})
    assert EventRSVP.query.one().user_id == data["member"]
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 200
    assert client.get(f"/my-castle/events/{ev.id}.ics").status_code == 200


def test_visitor_sees_the_note(app, client, data):
    ev = _event(data, starts=utcnow() + timedelta(days=1), access="paid")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert 'id="paid-only"' in page and "/auth/login" in page


def test_no_reminder_for_a_member_who_cannot_enter(app, data):
    ev = _event(data)
    _seat(data["member2"], data["batch"])
    db.session.add_all([EventRSVP(event_id=ev.id, user_id=data[k]) for k in ("member", "member2")]); db.session.commit()
    with app.test_request_context():
        run_due_reminders(now=SATURDAY - timedelta(minutes=20))
    assert {n.user_id for n in Notification.query.filter_by(message_key="notif.reminder_30m")} == {data["member2"]}


def test_admin_changes_the_weekly_times(app, client, data):
    ev = _event(data)
    login(client, "member@t.dev")
    assert client.get("/events/exclusive").status_code == 403
    client.post("/auth/logout"); login(client, "admin@t.dev")
    page = client.get("/events/exclusive").get_data(as_text=True)
    assert 'value="19:30"' in page and 'value="18:00"' in page and f"/events/{ev.id}" in page
    client.post("/events/exclusive", data={"day0": "5", "time0": "19:30", "day1": "1", "time1": "", "day2": "3",
                                           "time2": "20:15", "on2": "1", "day3": "9", "time3": "10:00"})
    with app.app_context():
        assert slots() == [(5, "19:30", False), (3, "20:15", True)]
        assert not paid_only(db.session.get(Event, ev.id))
    client.post("/events/exclusive", data={})
    with app.app_context():
        assert slots() == []                                # an emptied list stays empty
        save_slots([(5, "19:30", True)]); db.session.commit()
        assert paid_only(db.session.get(Event, ev.id))


def test_only_the_team_sets_it_and_templates_copy_it(app, client, data):
    form = {"title": "My talk", "tzo": "120", "duration": "30", "access": "paid",
            "starts_at": (utcnow() + timedelta(days=3)).replace(hour=9, minute=0).strftime("%Y-%m-%dT%H:%M")}
    login(client, "member@t.dev")
    assert 'name="access"' not in client.get("/events/").get_data(as_text=True)
    client.post("/events/new", data=form)
    ev = Event.query.one()
    assert ev.access is None
    client.post("/auth/logout"); login(client, "admin@t.dev")
    client.post(f"/events/{ev.id}/edit", data=form)
    assert ev.access == "paid"
    client.post("/auth/logout"); login(client, "member@t.dev")
    client.post(f"/events/{ev.id}/edit", data={**form, "access": "all"})       # the host cannot open it again
    assert ev.access == "paid"
    client.post("/auth/logout"); login(client, "admin@t.dev")
    tpl = {"action": "save", "title": "Template", "local_time": "10:00", "weekdays": ["0", "3"], "is_active": "1"}
    client.post("/events/templates", data=tpl)
    generate(8)
    row = EventTemplate.query.one()
    client.post("/events/templates", data={**tpl, "tpl_id": row.id, "access": "paid", "apply_upcoming": "1"})
    evs = Event.query.filter_by(template_id=row.id).all()
    assert evs and all(e.access == "paid" for e in evs)


def _teacher_seat(data):
    """Ms. Mihad's account: an ordinary member with a confirmed seat, marked as a teacher on the pairs page."""
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active", no_partner=True)); db.session.commit()


@pytest.mark.parametrize("minutes, expected", [(-31, False), (-29, True), (0, True), (20, True), (30, False)])
def test_teachers_session_near_the_time(app, data, minutes, expected):
    _teacher_seat(data)
    assert paid_only(_event(data, SATURDAY + timedelta(minutes=minutes), host="member")) is expected


def test_near_the_time_is_only_for_teachers(app, data):
    _seat(data["member"], data["batch"])
    assert not paid_only(_event(data, SATURDAY + timedelta(minutes=10), host="member"))


@pytest.mark.parametrize("opened, length, expected", [
    (-40, 30, False), (-40, 45, True), (-5, 20, True), (0, 20, True), (50, 20, True), (61, 20, False)])
def test_room_a_teacher_opens_without_an_event(app, data, opened, length, expected):
    _teacher_seat(data)
    at = TUESDAY + timedelta(minutes=opened)
    room = PracticeRoom(title="Tuesday", host_id=data["member"], created_at=at, ends_at=at + timedelta(minutes=length))
    other = PracticeRoom(title="Chat", host_id=data["member2"], created_at=at, ends_at=at + timedelta(minutes=length))
    db.session.add_all([room, other]); db.session.commit()
    assert room_paid_only(room) is expected and not room_paid_only(other)


def _slot_now():
    at = utcnow() + timedelta(hours=2, minutes=5)          # five minutes from now, in Sudan
    save_slots([(at.weekday(), at.strftime("%H:%M"), True)]); db.session.commit()


def test_teacher_opens_the_room_early_and_nobody_else_gets_in(app, client, data):
    _teacher_seat(data)
    _slot_now()
    login(client, "member@t.dev")
    client.post("/practice/new", data={"title": "Tuesday session", "minutes": "30"})
    room = PracticeRoom.query.one()
    assert client.get(f"/practice/room/{room.id}").status_code == 200
    client.post("/auth/logout"); login(client, "member2@t.dev")
    page = client.get(f"/practice/room/{room.id}")
    assert 'id="paid-only"' in page.get_data(as_text=True) and data["member2"] not in room.member_ids()
    for path in ("voice/join", "messages"):
        assert client.post(f"/practice/room/{room.id}/{path}", json={"body": "hi"}).status_code == 403
    for path in ("messages", "files", "screen/state", "voice/poll"):
        assert client.get(f"/practice/room/{room.id}/{path}").status_code == 403
    assert "ev-badge-gold" in client.get("/practice/").get_data(as_text=True)
    _seat(data["member2"], data["batch"])                   # her payment is confirmed: it opens
    assert client.get(f"/practice/room/{room.id}").status_code == 200


def test_member_already_inside_loses_the_room_when_it_becomes_exclusive(app, client, data):
    ev = _event(data, starts=utcnow() + timedelta(minutes=5), access="all")
    login(client, "member@t.dev")
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 200
    ev.access = "paid"; db.session.commit()
    assert client.get(f"/practice/room/{ev.room_id}/messages").status_code == 403
    assert client.get(f"/practice/room/{ev.room_id}/voice/poll").status_code == 403


def test_breakout_rooms_follow_the_session(app, client, data):
    ev = _event(data, starts=utcnow(), access="paid")
    b = PracticeRoom(title="Breakout", host_id=data["admin"], parent_id=ev.room_id); db.session.add(b); db.session.commit()
    login(client, "member@t.dev")
    assert client.get(f"/practice/room/{b.id}").status_code == 302


def test_challenge_room_stays_open_to_its_members(app, data):
    room = PracticeRoom(title="Challenge", host_id=data["trainer"], created_at=TUESDAY, ends_at=TUESDAY + timedelta(minutes=30))
    db.session.add(room); db.session.flush()
    assert room_paid_only(room)
    db.session.add(Challenge(skill="speaking", title_en="C", title_ar="ت", room_id=room.id,
                             starts_on=TUESDAY.date(), ends_on=TUESDAY.date())); db.session.commit()
    assert not room_paid_only(room)


def test_teacher_schedules_it_herself(app, client, data):
    _teacher_seat(data)
    _slot_now()
    login(client, "member@t.dev")
    assert 'name="access"' in client.get("/events/").get_data(as_text=True)
    starts = (utcnow() + timedelta(days=7, hours=2, minutes=5)).strftime("%Y-%m-%dT%H:%M")
    for kind in ("speaking", "listening", "study", "book_club", "new_member"):
        client.post("/events/new", data={"title": f"Session {kind}", "event_type": kind, "tzo": "120", "starts_at": starts, "access": ""})
    assert Event.query.count() == 5 and all(paid_only(e) for e in Event.query)
