"""The free month (app/free_month.py): new accounts open with it, and it renews for members who join 4 events and enter
two practice rooms during the month."""
from datetime import timedelta

import pytest

from app import free_month as fm
from app.extensions import db
from app.models import Event, Notification, PracticeRoom, User, VoiceSession
from app.models.base import utcnow
from tests.conftest import login
from tests.test_signup_landing import FORM


@pytest.fixture(autouse=True)
def _offer(app):
    app.config["FREE_MONTH_UNTIL"] = (utcnow() + timedelta(days=20)).strftime("%Y-%m-%d")


def _month(data, started_days_ago):
    """member@t.dev with a free month that started so many days ago."""
    u = db.session.get(User, data["member"])
    u.membership_status, u.membership_plan = "active", "free"
    u.membership_until = utcnow() + timedelta(days=30 - started_days_ago)
    db.session.commit()
    return u


def _room(u, when, seconds=600, event=False, kind=None, parent=None):
    r = PracticeRoom(title="Room", host_id=u.id, kind=kind, parent_id=parent)
    db.session.add(r)
    db.session.flush()
    if event:
        db.session.add(Event(title="Club", starts_at=when, created_by_id=u.id, room_id=r.id))
    if seconds:
        _voice(u, r.id, when, seconds)
    db.session.commit()
    return r


def _voice(u, room_id, when, seconds):
    db.session.add(VoiceSession(user_id=u.id, room_id=room_id, sid=f"s{room_id}", started_at=when, last_beat=when, seconds=seconds))
    db.session.commit()


def _commit(u, events=4, rooms=(0, 1, 0, 1)):
    p = fm.progress(u)
    for i in range(events):
        _room(u, p["begin"] + timedelta(days=1 + 2 * i), event=True)
    for week, n in enumerate(rooms):
        for i in range(n):
            _room(u, p["begin"] + timedelta(days=7 * week + 1 + i, hours=1))


def test_new_account_opens_with_a_month(app, client, data):
    r = client.post("/auth/register", data={**FORM, "full_name": "Amna Ali", "email": "amna@t.dev"})
    assert r.location.endswith("/my-castle/")
    u = User.query.filter_by(email="amna@t.dev").one()
    assert u.access() == ("member", 29) and u.membership_plan == "free"
    n = Notification.query.filter_by(user_id=u.id).one()
    assert n.message_key == "notif.free_month_start"
    html = client.get("/my-castle/").get_data(as_text=True)
    assert 'id="free-month"' in html and "0/4" in html and "0/2" in html


def test_offer_over_means_seven_days(app, client, data):
    app.config["FREE_MONTH_UNTIL"] = (utcnow() - timedelta(days=2)).strftime("%Y-%m-%d")
    client.post("/auth/register", data={**FORM, "full_name": "Amna Ali", "email": "amna@t.dev"})
    assert User.query.filter_by(email="amna@t.dev").one().access() == ("trial", 7)


def test_page_texts_follow_the_offer(app, client, data):
    client.set_cookie("lang", "ar")
    assert "ابدئي شهرك المجاني" in client.get("/how-it-works").get_data(as_text=True)
    page = client.get("/membership").get_data(as_text=True)
    assert "4 فعاليات" in page and "غرفتين للتدرّب خلال الشهر" in page and "كل أسبوع، ويُجدَّد" not in page and "7 أيام" not in page
    app.config["FREE_MONTH_UNTIL"] = "off"
    assert "7 أيام" in client.get("/membership").get_data(as_text=True)


def test_committed_member_is_renewed_once(app, client, data):
    u = _month(data, 27)
    _commit(u)
    end = u.membership_until
    assert fm.progress(u)["state"] == "done"
    assert fm.run_renewals() == 1 and fm.run_renewals() == 0
    db.session.refresh(u)
    assert u.membership_until == end + timedelta(days=30)
    p = fm.progress(u)
    assert p["state"] == "ahead" and p["events"] == 0           # the next month counts from zero
    assert Notification.query.filter_by(user_id=u.id, message_key="notif.free_renewed").count() == 1


def test_opening_her_page_renews_and_says_so(app, client, data):
    u = _month(data, 27)
    _commit(u)
    login(client, "member@t.dev")
    client.get("/my-castle/")
    db.session.refresh(u)
    assert (u.membership_until - utcnow()).days >= 32


@pytest.mark.parametrize("events,rooms", [(3, (2, 0, 0, 0)), (4, (0, 0, 1, 0))])
def test_not_committed_is_not_renewed(app, data, events, rooms):
    u = _month(data, 29)
    _commit(u, events, rooms)
    assert fm.progress(u)["state"] == "on"                 # still possible until the last day
    assert fm.run_renewals() == 0
    assert fm.progress(u, u.membership_until)["state"] == "missed"


def test_still_possible_in_the_middle(app, data):
    u = _month(data, 10)
    _commit(u, 1, (0, 1, 0, 0))                       # a week without a room is no problem
    p = fm.progress(u)
    assert p["state"] == "on" and (p["events"], p["rooms"], p["week"]) == (1, 1, 2)


def test_both_rooms_in_one_week_are_enough(app, data):
    u = _month(data, 10)
    _commit(u, 4, (2, 0, 0, 0))
    assert fm.progress(u)["rooms"] == 2 and fm.run_renewals() == 1


def test_an_older_welcome_message_says_the_month_too(app):
    from app.i18n import translate
    with app.test_request_context():
        for key, rooms in (("notif.free_month", "twice"), ("notif.free_month_start", "2 practice rooms")):
            text = translate(key, date="2027-01-28", events="4 events", rooms=rooms)
            assert rooms in text and "during the month" in text and "week" not in text


def test_what_counts(app, data):
    u = _month(data, 5)
    when = fm.progress(u)["begin"] + timedelta(days=1)
    _room(u, when, seconds=200)                       # too short
    _room(u, when, kind="pair")                       # a partner call is not a practice room
    short_event = _room(u, when, seconds=0, event=True)
    _room(u, when, parent=short_event.id)             # a breakout room counts for its event
    p = fm.progress(u)
    assert p["events"] == 1 and p["rooms"] == 0
    same = _room(u, when, seconds=200)
    _voice(u, same.id, when + timedelta(hours=5), 200)  # two short stays in one room: one visit
    _voice(u, same.id, when + timedelta(days=1), 900)
    assert fm.progress(u)["rooms"] == 1


def test_paid_plan_is_left_alone(app, data):
    u = _month(data, 27)
    _commit(u)
    u.membership_plan = "plus"
    db.session.commit()
    assert fm.progress(u) is None and fm.run_renewals() == 0


def test_admin_page_changes_the_rule_and_switches_renewal_off(app, client, data):
    u = _month(data, 27)
    _commit(u, 3)
    login(client, "admin@t.dev")
    page = client.get("/admin/free-month").get_data(as_text=True)
    assert "Sara Member" in page and "3/4" in page and "2/2" in page
    form = {"events": 3, "rooms": 2, "until": "2027-02-15"}
    client.post("/admin/free-month", data=form)
    assert fm.settings()["until"].isoformat() == "2027-02-15" and not fm.settings()["renew"]
    assert fm.run_renewals() == 0
    client.post("/admin/free-month", data={**form, "renew": "1"})
    assert fm.run_renewals() == 1
    client.post("/admin/free-month", data={**form, "until": ""})
    assert not fm.is_open()
    assert client.post("/admin/free-month", data={**form, "events": "x"}).status_code == 400


def test_members_cannot_open_the_admin_page(app, client, data):
    login(client, "member@t.dev")
    assert client.get("/admin/free-month").status_code == 403
