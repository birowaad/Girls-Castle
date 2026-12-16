"""Events redesign: tabs, chips, time-of-day and day filters, member time zone, save, RSVP + calendar, repeats, templates."""
from datetime import datetime, timedelta

from app.extensions import db
from app.models import Event, EventRSVP, SavedEvent, EventTemplate, PracticeRoom
from app.models.base import utcnow
from app.events.timing import time_of_day, offset_label, weekly_dates
from tests.conftest import login


def _ev(data, title, starts, **kw):
    room = PracticeRoom(title=title, host_id=data["admin"])
    db.session.add(room); db.session.flush()
    ev = Event(title=title, starts_at=starts, created_by_id=data["admin"], room_id=room.id, **kw)
    db.session.add(ev); db.session.commit()
    return ev


def _at_riyadh(days, hour):
    """UTC time for `hour` o'clock Riyadh time, `days` from now."""
    d = (utcnow() + timedelta(hours=3) + timedelta(days=days)).date()
    return datetime(d.year, d.month, d.day, hour) - timedelta(hours=3)


def test_helpers():
    assert offset_label(180) == "UTC+3" and offset_label(-330) == "UTC-5:30"
    assert time_of_day(datetime(2026, 1, 1, 8)) == "morning" and time_of_day(datetime(2026, 1, 1, 14)) == "afternoon"
    assert time_of_day(datetime(2026, 1, 1, 21)) == "evening" and time_of_day(datetime(2026, 1, 1, 2)) == "evening"
    first = datetime(2026, 12, 14, 20)  # a Monday
    got = weekly_dates(first, [0, 2], first.date() + timedelta(days=14))
    assert [d.weekday() for d in got] == [0, 2, 0, 2, 0]


def test_list_filters_tabs_and_chips(app, client, data):
    _ev(data, "Morning chat", _at_riyadh(1, 9), event_type="speaking", duration_minutes=20)
    _ev(data, "Evening long talk", _at_riyadh(1, 20), event_type="speaking", duration_minutes=60)
    _ev(data, "Grammar study", _at_riyadh(2, 15), event_type="study", is_featured=True, category="career")
    html = client.get("/events/").get_data(as_text=True)
    assert all(x in html for x in ["Morning chat", "Evening long talk", "Grammar study", "UTC+3"])
    short = client.get("/events/?type=speak_short").get_data(as_text=True)
    assert "Morning chat" in short and "Evening long talk" not in short
    long_ = client.get("/events/?type=speak_long").get_data(as_text=True)
    assert "Evening long talk" in long_ and "Morning chat" not in long_
    eve = client.get("/events/?tod=evening").get_data(as_text=True)
    assert "Evening long talk" in eve and "Morning chat" not in eve and "Grammar study" not in eve
    feat = client.get("/events/?tab=featured").get_data(as_text=True)
    assert "Grammar study" in feat and "Morning chat" not in feat
    assert "Grammar study" in client.get("/events/?topic=career").get_data(as_text=True)
    day = (utcnow() + timedelta(hours=3) + timedelta(days=2)).date().isoformat()
    one_day = client.get(f"/events/?day={day}").get_data(as_text=True)
    assert "Grammar study" in one_day and "Morning chat" not in one_day


def test_member_timezone_cookie_changes_shown_time(app, client, data):
    _ev(data, "Clock test", _at_riyadh(1, 18))  # 18:00 Riyadh = 15:00 UTC
    assert "6:00 PM" in client.get("/events/").get_data(as_text=True)
    client.set_cookie("tzo", "0")
    html = client.get("/events/").get_data(as_text=True)
    assert "3:00 PM" in html and "UTC+0" in html


def test_create_uses_member_time_zone_and_repeats(app, client, data):
    login(client, "member@t.dev")
    start = (utcnow() + timedelta(days=2)).replace(hour=20, minute=0, second=0, microsecond=0)
    until = (start + timedelta(days=13)).date()
    client.post("/events/new", data={"title": "Daily chat", "starts_at": start.strftime("%Y-%m-%dT%H:%M"), "tzo": "180",
                                     "event_type": "speaking", "duration": "20", "repeat_days": [str(i) for i in range(7)],
                                     "repeat_until": until.isoformat()})
    evs = Event.query.order_by(Event.starts_at).all()
    assert len(evs) == 14 and len({e.series_id for e in evs}) == 1 and evs[0].series_id
    assert evs[0].starts_at == start - timedelta(hours=3)  # stored in UTC
    assert all(len(e.rsvps) == 1 for e in evs)
    page = client.get(f"/events/{evs[0].id}").get_data(as_text=True)
    assert "Every day" in page and "Repeats" in page
    # members can't make trainer/club events
    client.post("/events/new", data={"title": "Pretend coach", "starts_at": start.strftime("%Y-%m-%dT%H:%M"), "event_type": "coach"})
    assert Event.query.filter_by(title="Pretend coach").first().event_type == "speaking"


def test_rsvp_confirm_dialog_calendar_and_cancel(app, client, data):
    ev = _ev(data, "Pronunciation together", _at_riyadh(1, 16), event_type="speaking", duration_minutes=15)
    login(client, "member@t.dev")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert 'id="rsvp-confirm"' in page and "I will attend" in page and "Admin will be expecting you" in page
    r = client.post(f"/events/{ev.id}/rsvp", data={"action": "join"})
    assert "added=1" in r.headers["Location"]
    assert EventRSVP.query.filter_by(event_id=ev.id, user_id=data["member"]).count() == 1
    client.post(f"/events/{ev.id}/rsvp", data={"action": "join"})  # double click doesn't cancel
    assert EventRSVP.query.filter_by(event_id=ev.id, user_id=data["member"]).count() == 1
    page = client.get(f"/events/{ev.id}?added=1").get_data(as_text=True)
    assert "data-autoopen" in page and "calendar.google.com" in page and "outlook.live.com" in page and f"/my-castle/events/{ev.id}.ics" in page
    assert "Cancel booking" in page and "You&#39;re going" in page
    client.post(f"/events/{ev.id}/rsvp", data={"action": "cancel"})
    assert EventRSVP.query.filter_by(event_id=ev.id, user_id=data["member"]).count() == 0


def test_save_and_my_events(app, client, data):
    ev = _ev(data, "Saved one", _at_riyadh(3, 19))
    _ev(data, "Not mine", _at_riyadh(3, 20))
    login(client, "member@t.dev")
    client.post(f"/events/{ev.id}/save", data={"next": "/events/"})
    assert SavedEvent.query.filter_by(user_id=data["member"]).count() == 1
    mine = client.get("/events/?tab=mine").get_data(as_text=True)
    assert "Saved one" in mine and "Not mine" not in mine
    r = client.post(f"/events/{ev.id}/save", data={"next": "//evil.example"})
    assert SavedEvent.query.count() == 0 and "evil" not in r.headers["Location"]


def test_templates_generate_daily_events(app, client, data):
    login(client, "member@t.dev")
    assert client.get("/events/templates").status_code == 403
    client.post("/auth/logout"); login(client, "admin@t.dev")
    assert client.get("/events/templates").status_code == 200
    client.post("/events/templates", data={"action": "starters"})
    assert EventTemplate.query.count() >= 3 and not EventTemplate.query.filter_by(is_active=True).count()
    client.post("/events/templates", data={"action": "save", "title": "Casual 15", "local_time": "23:59", "weekdays": [str(i) for i in range(7)],
                                           "event_type": "speaking", "category": "psychology", "duration": "15", "is_active": "1"})
    client.post("/events/templates", data={"action": "generate", "days": "7"})
    tpl = EventTemplate.query.filter_by(title="Casual 15").first()
    n = Event.query.filter_by(template_id=tpl.id).count()
    assert 6 <= n <= 7
    client.post("/events/templates", data={"action": "generate", "days": "7"})  # safe to run again
    assert Event.query.filter_by(template_id=tpl.id).count() == n
    ev = Event.query.filter_by(template_id=tpl.id).first()
    assert ev.category == "psychology" and ev.duration_minutes == 15 and ev.series_id
    assert "Every day" in client.get(f"/events/{ev.id}").get_data(as_text=True)
