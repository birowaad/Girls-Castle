"""The course circle: each batch's own community with its trainer."""
from app.extensions import db
from app.models import CirclePost, CircleReaction, Enrollment, Notification, Report
from tests.conftest import login

JSON = {"Accept": "application/json"}


def _seat(data, who, status="active"):
    db.session.add(Enrollment(user_id=data[who], batch_id=data["batch"], status=status))
    db.session.commit()


def _as(client, who):
    client.post("/auth/logout")
    login(client, f"{who}@t.dev")


def _notes(uid, key):
    return Notification.query.filter_by(user_id=uid, message_key=key).count()


def test_only_the_batch_and_its_team_get_in(app, client, data):
    _seat(data, "member")
    _seat(data, "member2", "pending")
    url = f"/courses/circle/{data['batch']}"
    assert client.get(url).status_code == 302
    for who, code in (("member", 200), ("trainer", 200), ("admin", 200), ("member2", 403), ("trainer2", 403)):
        _as(client, who)
        assert client.get(url).status_code == code, who
        assert client.post(url, data={"body": "hi from " + who}).status_code == (302 if code == 200 else 403), who
    post = CirclePost.query.first()
    for path in ("react", "pin", "delete", "report"):       # still as trainer2
        assert client.post(f"/courses/circle/message/{post.id}/{path}", data={"kind": "heart", "reason": "x"}).status_code == 403


def test_messages_replies_reactions_and_notifications(app, client, data):
    _seat(data, "member")
    _seat(data, "member2")
    url = f"/courses/circle/{data['batch']}"
    _as(client, "trainer")
    nonce = "a" * 32
    for _ in range(2):                                       # the same message sent again after a cut connection
        assert client.post(url, data={"body": "Welcome <all>", "nonce": nonce}, headers=JSON).json["ok"]
    client.post(url, data={"body": "Second"}, headers=JSON)
    first = CirclePost.query.order_by(CirclePost.id).first()
    assert CirclePost.query.count() == 2 and _notes(data["member"], "notif.circle_trainer") == 1
    _as(client, "member")
    course = client.get("/courses/speaking-course").get_data(as_text=True)
    assert url in course and "2 new" in course
    html = client.get(url).get_data(as_text=True)
    assert "Welcome &lt;all&gt;" in html
    assert "2 new" not in client.get("/courses/speaking-course").get_data(as_text=True)
    client.post(url, data={"body": "Thank you", "parent": first.id})
    assert _notes(data["trainer"], "notif.circle_reply") == 1 and _notes(data["trainer"], "notif.circle_new") == 0
    reply = CirclePost.query.filter_by(parent_id=first.id).one()
    assert client.post(url, data={"body": "nested", "parent": reply.id}).status_code == 400
    assert client.post(url, data={"body": " "}, headers=JSON).status_code == 400
    _as(client, "trainer")
    r = client.post(f"/courses/circle/message/{reply.id}/react", data={"kind": "heart"}, headers=JSON).json
    r = client.post(f"/courses/circle/message/{reply.id}/react", data={"kind": "star"}, headers=JSON).json
    assert r["counts"] == {"star": 1} and CircleReaction.query.count() == 1
    _as(client, "member2")
    assert "🌟 from the trainer" in client.get(url).get_data(as_text=True)


def test_pin_delete_and_report(app, client, data):
    _seat(data, "member")
    _seat(data, "member2")
    url = f"/courses/circle/{data['batch']}"
    _as(client, "member")
    client.post(url, data={"body": "Mine"})
    post = CirclePost.query.one()
    assert client.post(f"/courses/circle/message/{post.id}/pin").status_code == 403
    _as(client, "member2")
    assert client.post(f"/courses/circle/message/{post.id}/delete").status_code == 403
    client.post(f"/courses/circle/message/{post.id}/report", data={"reason": "rude"})
    _as(client, "admin")
    assert "Mine" in client.get("/admin/community").get_data(as_text=True)
    client.post(f"/admin/reports/{Report.query.one().id}/hide")
    _as(client, "member2")
    assert "Mine" not in client.get(url).get_data(as_text=True)
    assert client.post(f"/courses/circle/message/{post.id}/react", data={"kind": "heart"}).status_code == 404
    post.is_hidden = False
    db.session.commit()
    _as(client, "trainer")
    client.post(f"/courses/circle/message/{post.id}/pin")
    assert "📌" in client.get(url).get_data(as_text=True)
    client.post(url, data={"body": "answer", "parent": post.id})
    client.post(f"/courses/circle/message/{post.id}/delete")
    assert CirclePost.query.count() == 0 and Report.query.count() == 0


def test_pages(app, client, data):
    _seat(data, "member")
    _as(client, "member")
    url = f"/courses/circle/{data['batch']}"
    for n in range(17):
        client.post(url, data={"body": f"msg-{n}."})
    page1, page2 = (client.get(url + q).get_data(as_text=True) for q in ("", "?page=2"))
    assert "msg-16." in page1 and "msg-1." not in page1 and "msg-1." in page2
    old = CirclePost.query.filter_by(body="msg-0.").one()
    assert "page=2" in client.post(f"/courses/circle/message/{old.id}/react", data={"kind": "clap"}).headers["Location"]
