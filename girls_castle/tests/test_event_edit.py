"""Editing scheduled events: one date, the rest of a series, events made from a daily template, and the 120-minute length."""
from datetime import datetime, timedelta

from app.events.generate import generate
from app.extensions import db
from app.models import Event, EventRSVP, EventTemplate, Notification, PracticeRoom, ReminderLog
from app.models.base import utcnow
from tests.conftest import login

FMT = "%Y-%m-%dT%H:%M"


def _ev(owner, starts, duration=20, **kw):
    room = PracticeRoom(title="Old", host_id=owner, duration_minutes=duration, ends_at=starts + timedelta(minutes=duration + 30))
    db.session.add(room); db.session.flush()
    ev = Event(title="Old", starts_at=starts, duration_minutes=duration, created_by_id=owner, room_id=room.id, **kw)
    db.session.add(ev); db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=owner)); db.session.commit()
    return ev


def _form(ev, **kw):
    out = {"title": ev.title, "tzo": "180", "starts_at": (ev.starts_at + timedelta(hours=3)).strftime(FMT),
           "event_type": ev.event_type, "duration": str(ev.duration_minutes), "capacity": str(ev.capacity)}
    out.update(kw)
    return out


def _soon(days=3):
    return (utcnow() + timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)


def test_120_minutes_offered_and_saved(app, client, data):
    login(client, "member@t.dev")
    assert '<option value="120"' in client.get("/events/").get_data(as_text=True)
    client.post("/events/new", data={"title": "Long talk", "tzo": "180", "duration": "120", "starts_at": _soon().strftime(FMT)})
    ev = Event.query.filter_by(title="Long talk").one()
    assert ev.duration_minutes == 120 and ev.room.ends_at == ev.starts_at + timedelta(minutes=150)


def test_who_can_edit(app, client, data):
    ev = _ev(data["admin"], _soon())
    url = f"/events/{ev.id}/edit"
    assert "login" in client.get(url).headers["Location"]
    login(client, "member@t.dev")
    assert client.get(url).status_code == 403 and client.post(url, data=_form(ev, title="Hacked")).status_code == 403
    assert url not in client.get(f"/events/{ev.id}").get_data(as_text=True)
    client.post("/auth/logout"); login(client, "admin@t.dev")
    assert url in client.get(f"/events/{ev.id}").get_data(as_text=True) and url in client.get("/events/").get_data(as_text=True)
    page = client.get(url).get_data(as_text=True)
    assert 'value="Old"' in page and _form(ev)["starts_at"] in page


def test_edit_moves_room_notifies_and_reminds_again(app, client, data):
    ev = _ev(data["member"], _soon())
    db.session.add_all([EventRSVP(event_id=ev.id, user_id=data["member2"]),
                        ReminderLog(event_id=ev.id, user_id=data["member2"], kind="24h")])
    db.session.commit()
    new = ev.starts_at + timedelta(days=1, hours=1)
    login(client, "member@t.dev")
    client.post(f"/events/{ev.id}/edit", data=_form(ev, title="New name", duration="120", capacity="2", level="B1-B2",
                                                   starts_at=(new + timedelta(hours=3)).strftime(FMT),
                                                   kind="official", is_public="1", event_type="coach"))
    db.session.refresh(ev)
    assert (ev.title, ev.starts_at, ev.duration_minutes, ev.level) == ("New name", new, 120, "B1-B2")
    assert ev.room.title == "New name" and ev.room.ends_at == new + timedelta(minutes=150)
    assert ev.kind == "practice" and not ev.is_public and ev.event_type == "speaking"   # staff-only settings
    assert len(ev.rsvps) == 2 and ReminderLog.query.count() == 0
    note = Notification.query.filter_by(message_key="notif.event_moved").one()
    assert note.user_id == data["member2"] and note.param_dict()["n"] == "120"
    # the wording only: nobody is notified again
    client.post(f"/events/{ev.id}/edit", data=_form(ev, title="Third name"))
    assert ev.title == "Third name" and Notification.query.filter_by(message_key="notif.event_moved").count() == 1


def test_running_event_can_be_extended_but_not_moved_to_the_past(app, client, data):
    start = utcnow() - timedelta(minutes=10)
    ev = _ev(data["admin"], start, duration=30)
    login(client, "admin@t.dev")
    client.post(f"/events/{ev.id}/edit", data=_form(ev, duration="120"))
    assert ev.duration_minutes == 120 and ev.starts_at == start
    client.post(f"/events/{ev.id}/edit", data=_form(ev, starts_at=(start + timedelta(hours=2)).strftime(FMT)))
    assert ev.starts_at == start
    old = _ev(data["admin"], utcnow() - timedelta(hours=5))
    client.post(f"/events/{old.id}/edit", data=_form(old, title="Rewritten"))
    assert old.title == "Old"


def test_edit_one_date_or_the_rest_of_the_series(app, client, data):
    first = _soon()
    evs = [_ev(data["admin"], first + timedelta(days=7 * i), series_id="s1", repeat_days=str(first.weekday()),
               repeat_until=(first + timedelta(days=14)).date()) for i in range(3)]
    login(client, "admin@t.dev")
    assert "(2)" in client.get(f"/events/{evs[1].id}/edit").get_data(as_text=True)
    client.post(f"/events/{evs[0].id}/edit", data=_form(evs[0], title="Only this", scope="one"))
    assert [e.title for e in evs] == ["Only this", "Old", "Old"]
    client.post(f"/events/{evs[1].id}/edit", data=_form(evs[1], title="Rest", duration="120", scope="series",
                                                       starts_at=(evs[1].starts_at + timedelta(days=1, hours=3)).strftime(FMT)))
    assert [e.title for e in evs] == ["Only this", "Rest", "Rest"]
    assert [e.starts_at - first for e in evs] == [timedelta(0), timedelta(days=8), timedelta(days=15)]
    assert evs[2].duration_minutes == 120 and evs[2].repeat_day_list() == [(first.weekday() + 1) % 7]


def _template(client, **kw):
    form = {"action": "save", "title": "Daily", "local_time": "20:00", "weekdays": [str(i) for i in range(7)],
            "event_type": "speaking", "duration": "20", "capacity": "8", "is_active": "1"}
    form.update(kw)
    client.post("/events/templates", data=form)
    return EventTemplate.query.one()


def test_moved_template_event_is_not_created_again(app, client, data):
    login(client, "admin@t.dev")
    tpl = _template(client)
    n = generate(7)
    ev = Event.query.order_by(Event.starts_at.desc()).first()
    client.post(f"/events/{ev.id}/edit", data=_form(ev, starts_at=(ev.starts_at + timedelta(hours=4)).strftime(FMT)))
    assert ev.starts_at == ev.slot_at + timedelta(hours=1)
    assert generate(7) == 0 and Event.query.filter_by(template_id=tpl.id).count() == n


def test_template_edit_updates_upcoming_events(app, client, data):
    login(client, "admin@t.dev")
    tpl = _template(client)
    generate(7)
    evs = Event.query.order_by(Event.starts_at).all()[-3:]
    evs[0].title = "By hand"; db.session.commit()
    before = {e.id: e.starts_at for e in evs}
    assert 'name="apply_upcoming"' in client.get(f"/events/templates?edit={tpl.id}").get_data(as_text=True)
    _template(client, tpl_id=tpl.id, title="Daily 2", local_time="21:30", duration="120", apply_upcoming="1")
    assert [e.title for e in evs] == ["By hand", "Daily 2", "Daily 2"]
    assert all(e.starts_at == before[e.id] + timedelta(minutes=90) and e.duration_minutes == 120 for e in evs)
    n = Event.query.count()
    generate(7)
    days = [(e.starts_at + timedelta(hours=3)).date() for e in Event.query]
    assert len(days) == len(set(days)) and Event.query.count() - n <= 1
    # without the box the scheduled events stay as they were
    _template(client, tpl_id=tpl.id, title="Daily 3")
    assert Event.query.filter_by(title="Daily 3").count() == 0


def test_cancelled_template_event_stays_cancelled(app, client, data):
    login(client, "admin@t.dev")
    tpl = _template(client)
    n = generate(7)
    ev = Event.query.order_by(Event.starts_at.desc()).first()
    db.session.add(ReminderLog(event_id=ev.id, user_id=data["admin"], kind="24h")); db.session.commit()
    client.post(f"/events/{ev.id}/delete")
    assert ReminderLog.query.count() == 0   # sent reminders no longer block the cancellation
    assert generate(7) == 0 and Event.query.count() == n - 1 and tpl.is_active
    _template(client, tpl_id=tpl.id, local_time="21:00", apply_upcoming="1")   # nor does a new time bring it back
    generate(7)
    assert tpl.skip_dates and tpl.skip_dates not in {(e.starts_at + timedelta(hours=3)).date().isoformat() for e in Event.query}
    client.post(f"/events/{Event.query.order_by(Event.starts_at).first().id}/delete", data={"scope": "series"})
    assert Event.query.count() == 0 and not tpl.is_active and generate(7) == 0


def _repeat(client, ev, days, until, **kw):
    return client.post(f"/events/{ev.id}/edit", data=_form(ev, repeat_days=[str(d) for d in days], repeat_until=until and until.isoformat(), **kw),
                       follow_redirects=True).get_data(as_text=True)


def _dates():
    return [(e.starts_at + timedelta(hours=3)).date() for e in Event.query.order_by(Event.starts_at)]


def test_repeat_added_from_the_edit_page(app, client, data):
    ev = _ev(data["member"], _soon())
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["member2"])); db.session.commit()
    day, start = ev.starts_at.date(), ev.starts_at
    login(client, "admin@t.dev")
    page = client.get(f"/events/{ev.id}/edit").get_data(as_text=True)
    assert 'name="repeat_days"' in page and 'name="repeat_until"' in page
    other = (day.weekday() + 4) % 7
    _repeat(client, ev, [day.weekday(), other], day + timedelta(days=14), level="B1-B2")
    want = [day + timedelta(days=n) for n in (0, 4, 7, 11, 14)]
    assert _dates() == want
    evs = Event.query.order_by(Event.starts_at).all()
    assert evs[0].id == ev.id and ev.starts_at == start and len(ev.rsvps) == 2     # tonight's date and its bookings stay
    assert len({e.series_id for e in evs}) == 1 and ev.series_id and len({e.room_id for e in evs}) == 5
    for e in evs[1:]:
        assert (e.title, e.level, e.created_by_id, e.room.host_id) == ("Old", "B1-B2", data["member"], data["member"])
        assert e.room.ends_at == e.starts_at + timedelta(minutes=50) and [r.user_id for r in e.rsvps] == [data["member"]]
    assert Notification.query.count() == 0
    # filled in on the next visit; saving again, or after cancelling a date, adds nothing
    assert f'value="{want[-1].isoformat()}"' in client.get(f"/events/{ev.id}/edit").get_data(as_text=True)
    client.post(f"/events/{evs[1].id}/delete")
    _repeat(client, ev, sorted([day.weekday(), other]), want[-1], title="Renamed")
    assert ev.title == "Renamed" and _dates() == [want[0]] + want[2:]
    # a later last date adds only what comes after the old one
    _repeat(client, ev, [day.weekday(), other], day + timedelta(days=21))
    assert _dates() == [want[0]] + want[2:] + [day + timedelta(days=18), day + timedelta(days=21)]
    assert {e.repeat_until for e in Event.query} == {day + timedelta(days=21)}


def test_repeat_skips_times_already_scheduled(app, client, data):
    ev = _ev(data["admin"], _soon())
    _ev(data["admin"], ev.starts_at + timedelta(days=7))
    day = ev.starts_at.date()
    login(client, "admin@t.dev")
    _repeat(client, ev, [day.weekday()], day + timedelta(days=7))
    assert Event.query.count() == 2 and ev.series_id is None
    _repeat(client, ev, [day.weekday()], day + timedelta(days=14))
    assert _dates() == [day + timedelta(days=n) for n in (0, 7, 14)]


def test_half_filled_repeat_is_reported(app, client, data):
    ev = _ev(data["admin"], _soon())
    login(client, "admin@t.dev")
    msg = "The repeat was not added"
    client.set_cookie("lang", "en")
    page = _repeat(client, ev, [2, 6], None, title="Saved anyway")
    assert (msg in page or "لم يُضف التكرار" in page) and ev.title == "Saved anyway" and Event.query.count() == 1
    page = client.post("/events/new", data={"title": "Half", "tzo": "180", "duration": "20", "starts_at": _soon().strftime(FMT),
                                            "repeat_days": ["2"]}, follow_redirects=True).get_data(as_text=True)
    assert (msg in page or "لم يُضف التكرار" in page) and Event.query.filter_by(title="Half").count() == 1


def test_repeat_moves_with_the_series(app, client, data):
    ev = _ev(data["admin"], _soon())
    day = ev.starts_at.date()
    login(client, "admin@t.dev")
    _repeat(client, ev, [day.weekday()], day + timedelta(days=7))
    _repeat(client, ev, [day.weekday()], day + timedelta(days=15), scope="series",
            starts_at=(ev.starts_at + timedelta(days=1, hours=3)).strftime(FMT))
    assert _dates() == [day + timedelta(days=n) for n in (1, 8, 15)]


def test_template_events_have_no_repeat_fields(app, client, data):
    login(client, "admin@t.dev")
    _template(client)
    generate(7)
    ev = Event.query.order_by(Event.starts_at.desc()).first()
    n = Event.query.count()
    assert 'name="repeat_days"' not in client.get(f"/events/{ev.id}/edit").get_data(as_text=True)
    _repeat(client, ev, [0, 1, 2], ev.starts_at.date() + timedelta(days=30))
    assert Event.query.count() == n


def test_a_long_daily_repeat_can_be_continued(app, client, data):
    ev = _ev(data["admin"], _soon())
    day = ev.starts_at.date()
    login(client, "admin@t.dev")
    _repeat(client, ev, range(7), day + timedelta(days=60))
    assert Event.query.count() == 37 and ev.repeat_until == day + timedelta(days=36)
    _repeat(client, ev, range(7), day + timedelta(days=60))
    assert _dates() == [day + timedelta(days=n) for n in range(61)]
