"""A paid-course student books only her own trainer's events; some hosts are for one batch only (events/own_trainer.py)."""
from datetime import date, timedelta

import pytest

from app.events.exclusive import can_attend, lock_reason
from app.events.own_trainer import host_batches, save_host_batches
from app.extensions import db
from app.models import Batch, Enrollment, Event, EventRSVP, Notification, PracticeRoom, Program, User
from app.models.base import utcnow
from app.telegram.reminders import run_due_reminders
from tests.conftest import login, make


def _event(data, host, access=None, **kw):
    room = PracticeRoom(title="Talk", host_id=data[host], capacity=8)
    db.session.add(room); db.session.flush()
    kw.setdefault("starts_at", utcnow() + timedelta(minutes=5))
    ev = Event(title="Talk", created_by_id=data[host], room_id=room.id, access=access, **kw)
    db.session.add(ev); db.session.commit()
    return ev


def _seat(uid, batch_id, **kw):
    db.session.add(Enrollment(user_id=uid, batch_id=batch_id, **{"status": "active", **kw})); db.session.commit()


@pytest.fixture
def world(app, data):
    """No weekly times; trainer teaches `batch`, trainer2 teaches `batch2`; member is a student of `batch`."""
    from app.events.exclusive import save_slots
    save_slots([])
    db.session.commit()
    data["trainer2"] = User.query.filter_by(email="trainer2@t.dev").one().id
    _seat(data["member"], data["batch"])
    return data


def why(ev, uid):
    db.session.expire_all()
    return lock_reason(ev, db.session.get(User, uid))


def test_who_may_book_whose_event(world):
    m, m2 = world["member"], world["member2"]
    assert why(_event(world, "trainer"), m) is None              # her own trainer
    other = _event(world, "trainer2")
    assert why(other, m) == "trainer"
    assert why(_event(world, "admin"), m) is None                # the administration, not another trainer
    assert why(_event(world, "member2"), m) is None              # hosted by a member
    assert why(other, m2) is None                                # not in a paid course: as before
    for team in ("admin", "trainer"):
        assert why(other, world[team]) is None
    _seat(m2, world["batch2"])
    assert why(_event(world, "member2"), m) is None              # hosted by a student of another course


def test_opened_or_linked_events_stay_open(world):
    m = world["member"]
    assert why(_event(world, "trainer2", access="all"), m) is None
    assert why(_event(world, "trainer2", is_public=True), m) is None
    assert why(_event(world, "trainer2", batch_id=world["batch"]), m) is None
    assert why(_event(world, "trainer2", access="paid"), m) == "trainer"
    assert why(_event(world, "trainer2", access="paid"), world["member2"]) == "paid"


def test_two_courses_finished_and_unconfirmed(world):
    ev = _event(world, "trainer2")
    m, m2 = world["member"], world["member2"]
    _seat(m, world["batch2"])
    assert why(ev, m) is None                                    # both trainers are hers
    _seat(m2, world["batch"], status="pending")
    assert why(ev, m2) is None                                   # payment not confirmed: still an ordinary member
    Enrollment.query.filter_by(user_id=m2).one().status = "active"; db.session.commit()
    assert why(ev, m2) == "trainer"
    db.session.get(Batch, world["batch"]).end_date = date.today() - timedelta(days=1); db.session.commit()
    assert why(ev, m2) is None                                   # her course is over


def test_lead_trainer_and_teacher_with_a_seat(world):
    b = db.session.get(Batch, world["batch"])
    b.program.lead_instructor_id, b.instructor_id = b.instructor_id, None; db.session.commit()
    assert why(_event(world, "trainer"), world["member"]) is None
    _seat(world["admin"], b.id, no_partner=True)
    ev = _event(world, "admin")
    assert why(ev, world["member"]) is None
    _seat(world["member2"], world["batch2"])
    assert why(ev, world["member2"]) == "trainer"                # an admin who teaches is a trainer too


def test_enforced_on_page_booking_room_calendar_and_reminders(client, world):
    ev = _event(world, "trainer2")
    login(client, "member@t.dev")
    client.get("/lang/ar")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert "هذه الفعالية لطالبات مدرّبة أخرى" in page and 'id="rsvp-form"' not in page and "/programs/\"" not in page.split('id="paid-only"')[1].split("</div>")[0]
    r = client.post(f"/events/{ev.id}/rsvp", data={"action": "join"}, follow_redirects=True)
    assert "مدرّبة غير مدرّبتك" in r.get_data(as_text=True) and EventRSVP.query.count() == 0
    r = client.get(f"/practice/room/{ev.room_id}")
    assert r.status_code == 302 and f"/events/{ev.id}#paid-only" in r.location
    assert client.post(f"/practice/room/{ev.room_id}/voice/join").status_code == 403
    assert client.get(f"/my-castle/events/{ev.id}.ics").status_code == 403
    assert f'/practice/room/{ev.room_id}"' not in client.get("/practice/").get_data(as_text=True)
    db.session.add(EventRSVP(event_id=ev.id, user_id=world["member"])); db.session.commit()      # booked before the rule
    run_due_reminders(now=ev.starts_at - timedelta(minutes=20))
    assert Notification.query.filter_by(user_id=world["member"], message_key="notif.reminder_30m").count() == 0
    client.post(f"/events/{ev.id}/rsvp", data={"action": "cancel"})
    assert EventRSVP.query.count() == 0
    own = _event(world, "trainer")
    client.post(f"/events/{own.id}/rsvp", data={"action": "join"})
    assert EventRSVP.query.one().event_id == own.id and client.get(f"/practice/room/{own.room_id}").status_code == 200


@pytest.mark.parametrize("access", [None, "all", "paid"])
def test_host_for_one_batch_only(client, world, access):
    save_host_batches([(world["trainer2"], world["batch"])]); db.session.commit()
    ev = _event(world, "trainer2", access=access)
    m = db.session.get(User, world["member"])
    m.membership_status, m.trial_ends_at = "guest", utcnow() - timedelta(days=1); db.session.commit()
    assert can_attend(ev, m)                                     # her seat opens it, even without a membership
    assert why(ev, world["member2"]) == "batch" and why(ev, world["admin"]) is None
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)  # a visitor
    assert 'id="paid-only"' in page
    login(client, "member2@t.dev")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert 'id="paid-only"' in page and "Batch 1" in page and 'id="rsvp-form"' not in page
    client.post(f"/events/{ev.id}/rsvp", data={"action": "join"})
    assert EventRSVP.query.count() == 0 and client.get(f"/practice/room/{ev.room_id}").status_code == 302
    client.post("/auth/logout"); login(client, "member@t.dev")
    assert 'id="rsvp-form"' in client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 200


def test_ms_mihad_is_set_from_the_start(app, data):
    level2 = db.session.get(Program, 2)
    first = Batch.query.filter_by(program_id=2).one()
    db.session.add(Batch(program=level2, name="Batch 2", start_date=first.start_date + timedelta(days=60),
                         end_date=first.end_date + timedelta(days=60), status="open"))
    u = make("mihad@t.dev", "member", "Mihad Kh"); u.id = 22
    db.session.commit()
    with app.app_context():
        assert host_batches() == [(22, first.id)]


def test_admin_edits_the_hosts(app, client, data):
    login(client, "admin@t.dev")
    ins = db.session.get(Batch, data["batch"]).instructor
    assert "no account linked" not in client.get("/events/exclusive").get_data(as_text=True)
    ins.user_id = None; db.session.commit()
    client.get("/lang/en")
    assert "no account linked" in client.get("/events/exclusive").get_data(as_text=True)
    client.post("/events/exclusive", data={"form": "hosts", "host0": data["trainer"], "batch0": data["batch"], "host1": "", "batch1": ""})
    with app.app_context():
        assert host_batches() == [(data["trainer"], data["batch"])]
    client.post("/events/exclusive", data={"form": "hosts"})
    with app.app_context():
        assert host_batches() == []
