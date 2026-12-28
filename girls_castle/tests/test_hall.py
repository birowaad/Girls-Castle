"""The castle community: one page where all members talk and announce their events."""
from datetime import timedelta

from app.extensions import db
from app.models import CirclePost, Enrollment, Event, Notification, Report, User
from app.models.base import utcnow
from tests.conftest import login

JSON = {"Accept": "application/json"}
URL = "/community/"


def _as(client, who):
    client.post("/auth/logout")
    login(client, f"{who}@t.dev")


def _set(data, who, **values):
    u = db.session.get(User, data[who])
    for k, v in values.items():
        setattr(u, k, v)
    db.session.commit()


def _seat(data, who, status="active"):
    db.session.add(Enrollment(user_id=data[who], batch_id=data["batch"], status=status))
    db.session.commit()


def _event(data, who, title="Coffee talk", **kw):
    ev = Event(title=title, created_by_id=data[who], starts_at=kw.pop("starts_at", utcnow() + timedelta(days=2)), access="all", **kw)
    db.session.add(ev)
    db.session.commit()
    return ev


def _html(client, q=""):
    return client.get(URL + q).get_data(as_text=True)


def test_who_gets_in(app, client, data):
    assert client.get(URL).status_code == 302 and "/auth/login" in client.get(URL).headers["Location"]
    for who in ("member", "trainer", "admin"):
        _as(client, who)
        assert client.get(URL).status_code == 200, who
        assert client.post(URL, data={"body": f"hello from {who}"}).status_code == 302
    _set(data, "member2", membership_status="expired")
    _as(client, "member2")
    assert "/membership" in client.get(URL).headers["Location"]
    client.post(URL, data={"body": "no"})
    assert CirclePost.query.count() == 3
    _seat(data, "member2")                            # a paid-course student takes part even without a membership
    post = CirclePost.query.first()
    assert "hello from member" in _html(client)
    assert client.post(f"/courses/circle/message/{post.id}/react", data={"kind": "heart"}, headers=JSON).json["ok"]


def test_menu_number_replies_and_page_place(app, client, data):
    _set(data, "member2", created_at=utcnow() - timedelta(days=3))
    _as(client, "member")
    for n in range(16):
        client.post(URL, data={"body": f"msg-{n}."})
    first = CirclePost.query.order_by(CirclePost.id).first()
    r = client.post(URL, data={"body": "own reply", "parent": first.id})
    assert "/community/?page=2#m" in r.headers["Location"]
    _as(client, "member2")
    badge = '<em class="app-badge">16</em>'
    assert badge in client.get("/my-castle/").get_data(as_text=True)
    page1, page2 = _html(client), _html(client, "?page=2")
    assert "msg-15." in page1 and "msg-0." not in page1 and "own reply" in page2
    assert badge not in client.get("/my-castle/").get_data(as_text=True)
    for _ in range(2):
        client.post(URL, data={"body": "me too", "parent": first.id, "nonce": "b" * 32})
    assert CirclePost.query.filter_by(body="me too").count() == 1
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.hall_reply").count() == 1
    assert client.post(URL, data={"body": " "}, headers=JSON).status_code == 400


def test_course_group_messages_stay_private(app, client, data):
    _seat(data, "member")
    _as(client, "member")
    client.post(f"/courses/circle/{data['batch']}", data={"body": "secret words"})
    secret = CirclePost.query.one()
    client.post(URL, data={"body": "in our name", "group": data["batch"]})
    assert client.post(URL, data={"body": "x", "parent": secret.id}).status_code == 400
    _as(client, "member2")
    html = _html(client)
    assert "secret words" not in html and "in our name" in html
    assert "Group <bdi>Speaking Course</bdi>" in html and f"?group={data['batch']}" in html
    assert client.post("/community/report", data={"hall_post_id": secret.id, "reason": "abc"}).status_code == 404
    client.post(URL, data={"body": "not my group", "group": data["batch"]})
    assert CirclePost.query.filter_by(body="not my group").one().tag_batch_id is None
    filtered = _html(client, f"?group={data['batch']}")
    assert "in our name" in filtered and "not my group" not in filtered
    _as(client, "member")
    assert "in our name" not in client.get(f"/courses/circle/{data['batch']}").get_data(as_text=True)


def test_who_announces_an_event(app, client, data):
    ev = _event(data, "member")
    _as(client, "member")                             # the trial week: talking only
    assert "Students of the paid courses and members with an active membership" in _html(client)
    assert client.post(URL, data={"event_id": ev.id}, headers=JSON).status_code == 400
    assert "announce_this" not in client.get(f"/events/{ev.id}").get_data(as_text=True)
    _set(data, "member", membership_status="active")
    page = client.get(f"/events/{ev.id}").get_data(as_text=True)
    assert f"/community/?event={ev.id}#write" in page
    assert f'<option value="{ev.id}" selected>' in _html(client, f"?event={ev.id}")
    assert client.post(URL, data={"event_id": ev.id, "nonce": "c" * 32}, headers=JSON).json["ok"]
    assert client.post(URL, data={"event_id": ev.id, "nonce": "c" * 32}, headers=JSON).json["ok"]
    assert client.post(URL, data={"event_id": ev.id}, headers=JSON).status_code == 400      # announced already
    assert CirclePost.query.count() == 1
    assert "See its post" in client.get(f"/events/{ev.id}").get_data(as_text=True)
    _seat(data, "member2")
    _as(client, "member2")
    assert client.post(URL, data={"event_id": ev.id}, headers=JSON).status_code == 400      # not her event
    hers = _event(data, "member2", "Book hour")
    assert client.post(URL, data={"event_id": hers.id, "body": "Join me"}, headers=JSON).json["ok"]
    html = _html(client, "?show=events")
    assert "Coffee talk" in html and "Book hour" in html and f'href="/events/{ev.id}"' in html
    assert "Coffee talk" not in _html(client, "?show=talk")


def test_weekly_event_is_announced_once(app, client, data):
    _set(data, "member", membership_status="active")
    a = _event(data, "member", "Weekly", series_id="s1")
    b = _event(data, "member", "Weekly", series_id="s1", starts_at=utcnow() + timedelta(days=9))
    _as(client, "member")
    assert _html(client).count(">Weekly · ") == 1                  # one date stands for the series
    assert client.post(URL, data={"event_id": a.id}, headers=JSON).json["ok"]
    assert client.post(URL, data={"event_id": b.id}, headers=JSON).status_code == 400


def test_announce_from_the_schedule_form_then_cancel(app, client, data):
    when = (utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    form = {"title": "New chat", "starts_at": when, "tzo": "0", "announce": "1"}
    _as(client, "member2")
    client.post("/events/new", data=form)                       # a trial member: the event is made, not announced
    assert Event.query.count() == 1 and CirclePost.query.count() == 0
    _set(data, "member", membership_status="active")
    _as(client, "member")
    assert 'name="announce" value="1" checked' in client.get("/events/?announce=1").get_data(as_text=True)
    client.post("/events/new", data=form)
    post = CirclePost.query.one()
    assert post.is_event and post.event.created_by_id == data["member"]
    client.post(f"/events/{post.event_id}/delete")
    assert CirclePost.query.one().event_id is None and "This event was cancelled" in _html(client)


def test_report_hide_pin_and_delete(app, client, data):
    _as(client, "member")
    client.post(URL, data={"body": "Mine"})
    post = CirclePost.query.one()
    _as(client, "trainer")
    assert client.post(f"/courses/circle/message/{post.id}/pin").status_code == 403
    assert client.post(f"/courses/circle/message/{post.id}/delete").status_code == 403
    client.post("/community/report", data={"hall_post_id": post.id, "reason": "rude"})
    _as(client, "admin")
    client.post(f"/courses/circle/message/{post.id}/pin")
    assert "📌" in _html(client)
    assert "Mine" in client.get("/admin/community").get_data(as_text=True)
    client.post(f"/admin/reports/{Report.query.one().id}/hide")
    assert "Mine" not in _html(client)
    post.is_hidden = False
    db.session.commit()
    r = client.post(f"/courses/circle/message/{post.id}/delete")
    assert r.headers["Location"].endswith("/community/") and CirclePost.query.count() == 0
