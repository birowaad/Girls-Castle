"""Events linked to a batch: every student with a confirmed seat is reminded and can enter without booking."""
from datetime import datetime, timedelta

from app.events.generate import generate
from app.events.timing import when_text
from app.extensions import db
from app.models import Enrollment, Event, EventRSVP, EventTemplate, Notification, PracticeRoom, User
from app.models.base import utcnow
from app.telegram.reminders import run_due_reminders
from tests.conftest import login, make

FMT = "%Y-%m-%dT%H:%M"
START = datetime(2027, 1, 2, 16, 0)          # Saturday 6:00 pm in Sudan


def _event(data, starts=START, **kw):
    room = PracticeRoom(title="Know each other", host_id=data["admin"], capacity=8)
    db.session.add(room); db.session.flush()
    ev = Event(title="Know each other", starts_at=starts, created_by_id=data["admin"], room_id=room.id, **kw)
    db.session.add(ev); db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["admin"])); db.session.commit()
    return ev


def _seat(user_id, batch_id, status="active"):
    db.session.add(Enrollment(user_id=user_id, batch_id=batch_id, status=status)); db.session.commit()


def _reminded(key):
    return {n.user_id for n in Notification.query.filter_by(message_key="notif.reminder_" + key)}


def test_only_booked_members_without_a_batch(app, data):
    _seat(data["member"], data["batch"])
    ev = _event(data)
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["member2"])); db.session.commit()
    with app.test_request_context():
        run_due_reminders(now=START - timedelta(minutes=20))
    assert _reminded("30m") == {data["admin"], data["member2"]}


def test_whole_batch_reminded_once_without_booking(app, data):
    waiting = make("w@t.dev", "member"); db.session.commit()
    _seat(data["member"], data["batch"]); _seat(waiting.id, data["batch"], "pending"); _seat(data["member2"], data["batch2"])
    ev = _event(data, batch_id=data["batch"])
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["member"])); db.session.commit()   # booked too: still one reminder
    with app.test_request_context():
        assert run_due_reminders(now=START - timedelta(hours=23)) == 2
        assert run_due_reminders(now=START - timedelta(hours=5)) == 0
        _seat(data["member2"], data["batch"])                                               # joined the batch the same day
        assert run_due_reminders(now=START - timedelta(hours=5)) == 1
        assert run_due_reminders(now=START - timedelta(minutes=29)) == 3
    assert _reminded("tomorrow") == {data["admin"], data["member"]} and _reminded("today") == {data["member2"]}
    assert _reminded("30m") == {data["admin"], data["member"], data["member2"]}
    note = Notification.query.filter_by(message_key="notif.reminder_today").one()
    assert "6:00 م بتوقيت السودان (7:00 م بتوقيت مكة)" in note.param_dict()["when_ar"]


def test_when_text_across_midnight():
    text = when_text(datetime(2027, 1, 2, 21, 30), "en")
    assert "11:30 PM Sudan time" in text and "12:30 AM Makkah time" in text and text.startswith("2 ") and "3 " in text


def test_when_text_uses_her_zone_after_sudan_time():
    at = datetime(2026, 12, 26, 17, 30)
    assert when_text(at, "ar", 120).endswith("، 7:30 م بتوقيت السودان")            # in Sudan: nothing else
    assert when_text(at, "ar", 180).endswith("7:30 م بتوقيت السودان (8:30 م بتوقيتك)")
    assert when_text(at, "en", -300).endswith("7:30 PM Sudan time (12:30 PM your time)")
    assert when_text(at, "ar").endswith("7:30 م بتوقيت السودان (8:30 م بتوقيت مكة)")  # zone not known yet


def test_batch_student_enters_without_booking_or_membership(app, client, data):
    ev = _event(data, starts=utcnow() + timedelta(minutes=5), batch_id=data["batch"])
    for uid in (data["member"], data["member2"]):
        u = db.session.get(User, uid)
        u.membership_status, u.trial_ends_at = "guest", utcnow() - timedelta(days=1)
    _seat(data["member"], data["batch"])
    login(client, "member@t.dev")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert f"/practice/room/{ev.room_id}" in page
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 200
    assert "Know each other" in client.get("/my-castle/").get_data(as_text=True)
    client.post("/auth/logout"); login(client, "member2@t.dev")
    assert client.get(f"/practice/room/{ev.room_id}").status_code == 302


def test_who_can_link_a_batch(app, client, data):
    _seat(data["member"], data["batch"])
    form = {"title": "Saturday talk", "tzo": "120", "duration": "90", "starts_at": (utcnow() + timedelta(days=3)).strftime(FMT),
            "batch_id": str(data["batch"]), "capacity": "2"}
    login(client, "member@t.dev")
    assert 'name="batch_id"' not in client.get("/events/").get_data(as_text=True)
    client.post("/events/new", data=form)
    assert Event.query.one().batch_id is None
    client.post("/auth/logout"); login(client, "trainer2@t.dev")           # not her batch
    client.post("/events/new", data=form)
    assert Event.query.order_by(Event.id.desc()).first().batch_id is None
    client.post("/auth/logout"); login(client, "admin@t.dev")
    ev = Event.query.first()
    client.post(f"/events/{ev.id}/edit", data=form)
    assert ev.batch_id == data["batch"]
    # the host edits her event afterwards: the link stays, and the batch hears about the new time
    client.post("/auth/logout"); login(client, "member@t.dev")
    client.post(f"/events/{ev.id}/edit", data={**form, "batch_id": "", "duration": "60"})
    assert ev.batch_id == data["batch"] and ev.duration_minutes == 60
    client.post("/auth/logout"); login(client, "admin@t.dev")
    client.post(f"/events/{ev.id}/edit", data={**form, "batch_id": ""})
    assert ev.batch_id is None and Notification.query.filter_by(message_key="notif.event_moved").count() >= 1


def test_weekly_series_and_template_keep_the_batch(app, client, data):
    _seat(data["member"], data["batch"]); _seat(data["member2"], data["batch"])
    login(client, "admin@t.dev")
    first = (utcnow() + timedelta(days=2)).replace(hour=18, minute=0)
    client.post("/events/new", data={"title": "Weekly", "tzo": "120", "starts_at": first.strftime(FMT), "capacity": "2",
                                     "batch_id": str(data["batch"]), "repeat_days": str(first.weekday()),
                                     "repeat_until": (first + timedelta(days=15)).date().isoformat()})
    rows = Event.query.filter_by(title="Weekly").all()
    assert len(rows) == 3 and {(e.batch_id, e.capacity, e.room.capacity) for e in rows} == {(data["batch"], 3, 3)}
    tpl = {"action": "save", "title": "Template", "local_time": "19:00", "weekdays": ["5"], "capacity": "2", "is_active": "1"}
    client.post("/events/templates", data=tpl)
    row = EventTemplate.query.one()
    generate(8)
    evs = Event.query.filter_by(template_id=row.id).all()
    assert evs and all(e.batch_id is None for e in evs)
    client.post("/events/templates", data={**tpl, "tpl_id": row.id, "batch_id": str(data["batch"]), "apply_upcoming": "1"})
    assert all(e.batch_id == data["batch"] and e.capacity == 3 for e in evs)
    assert client.get(f"/events/templates?edit={row.id}").status_code == 200


def test_one_hour_reminder_on_telegram(app, data, monkeypatch):
    from app.telegram import bot
    app.config.update(TELEGRAM_BOT_TOKEN="1:A", TELEGRAM_BOT_USERNAME="GirlsCastleBot", SITE_URL="https://castle.example")
    sent = []
    monkeypatch.setattr(bot, "call", lambda method, payload, timeout=8: sent.append(payload) or {"ok": True})
    db.session.get(User, data["member"]).profile.telegram_chat_id = "555"
    _seat(data["member"], data["batch"])
    ev = _event(data, batch_id=data["batch"])
    with app.test_request_context():
        assert run_due_reminders(now=START - timedelta(minutes=61)) == 0
        assert run_due_reminders(now=START - timedelta(minutes=60)) == 2      # the student and the host
        assert run_due_reminders(now=START - timedelta(minutes=40)) == 0
        assert run_due_reminders(now=START - timedelta(minutes=30)) == 2      # the 30-minute one still follows
    assert _reminded("1h") == {data["admin"], data["member"]}
    assert len(sent) == 2 and "within the hour" in sent[0]["text"] and "6:00 PM Sudan" in sent[0]["text"]
    assert sent[0]["reply_markup"]["inline_keyboard"][0][0]["url"].endswith(f"/events/{ev.id}")
