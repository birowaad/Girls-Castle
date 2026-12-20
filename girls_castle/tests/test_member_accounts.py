"""Admin > Members: add an account, edit her details, delete (or only deactivate) with the safety rules."""
from app.extensions import db
from app.models import (User, Enrollment, Notification, Post, Friendship, PracticeRoom,
                        PlacementAttempt, Instructor)
from tests.conftest import login, make


def _admin(client, data):
    login(client, "admin@t.dev")


def test_admin_adds_member_with_reset_link(client, data):
    _admin(client, data)
    assert client.get("/admin/members/new").status_code == 200
    r = client.post("/admin/members/new", data={"full_name": "Huda Ali", "email": "Huda@T.dev", "telegram_username": "@huda_ali",
                                                 "country": "sudan", "english_level": "A1-A2", "preferred_language": "ar",
                                                 "role": "member"})
    assert r.status_code == 200 and b"/auth/reset/" in r.data
    u = User.query.filter_by(email="huda@t.dev").one()
    assert u.role.name == "member" and u.profile.telegram_username == "huda_ali" and u.access()[0] == "trial"


def test_add_member_with_password_and_duplicate_email(client, data):
    _admin(client, data)
    r = client.post("/admin/members/new", data={"full_name": "Noor", "email": "noor@t.dev", "country": "egypt",
                                                 "english_level": "B1-B2", "preferred_language": "en", "role": "member",
                                                 "password": "StrongPass123"})
    assert r.status_code == 302
    assert User.query.filter_by(email="noor@t.dev").one().check_password("StrongPass123")
    r = client.post("/admin/members/new", data={"full_name": "Dup", "email": "member@t.dev", "country": "egypt",
                                                 "english_level": "B1-B2", "preferred_language": "en", "role": "member"})
    assert r.status_code == 200 and User.query.filter_by(full_name="Dup").count() == 0


def test_plain_admin_cannot_create_admins(client, data):
    make("plain@t.dev", "admin", "Plain Admin")
    db.session.commit()
    login(client, "plain@t.dev")
    client.post("/admin/members/new", data={"full_name": "Boss", "email": "boss@t.dev", "country": "egypt",
                                             "english_level": "B1-B2", "preferred_language": "en", "role": "super_admin"})
    assert User.query.filter_by(email="boss@t.dev").count() == 0
    # and can't edit or delete the super admin
    assert client.get(f"/admin/members/{data['admin']}/edit").status_code == 403
    assert "المديرة العامة".encode() in client.get(f"/admin/members/{data['admin']}/delete").data \
        or b"Only the super admin" in client.get(f"/admin/members/{data['admin']}/delete").data
    client.post(f"/admin/members/{data['admin']}/delete")
    assert db.session.get(User, data["admin"]) is not None


def test_edit_member(client, data):
    _admin(client, data)
    assert client.get(f"/admin/members/{data['member']}/edit").status_code == 200
    r = client.post(f"/admin/members/{data['member']}/edit", data={"full_name": "Sara New", "email": "sara.new@t.dev",
                    "telegram_username": "+249912345678", "country": "sudan", "english_level": "B2-C1",
                    "preferred_language": "ar"})
    assert r.status_code == 302
    u = db.session.get(User, data["member"])
    assert (u.full_name, u.email, u.profile.english_level, u.profile.telegram_username) == \
        ("Sara New", "sara.new@t.dev", "B2-C1", "+249912345678")
    r = client.post(f"/admin/members/{data['member']}/edit", data={"full_name": "X", "email": "member2@t.dev",
                    "country": "sudan", "english_level": "B2-C1", "preferred_language": "ar"})
    assert db.session.get(User, data["member"]).email == "sara.new@t.dev"


def test_members_cannot_reach_pages(client, data):
    login(client, "member@t.dev")
    for url in ("/admin/members/new", f"/admin/members/{data['member2']}/edit", f"/admin/members/{data['member2']}/delete"):
        assert client.get(url).status_code in (302, 403)
    login(client, "trainer@t.dev")
    assert client.get("/admin/members/new").status_code == 403


def test_delete_account_with_only_personal_data(client, data):
    uid, other = data["member"], data["member2"]
    db.session.add_all([Notification(user_id=uid, message_key="notif.feedback", link="/"),
                        Enrollment(user_id=uid, batch_id=data["batch2"], status="pending"),
                        Friendship(requester_id=uid, addressee_id=other),
                        PlacementAttempt(user_id=uid, suggested_level="A1-A2")])
    db.session.add(PracticeRoom(host_id=uid, title="Chat"))
    db.session.commit()
    _admin(client, data)
    page = client.get(f"/admin/members/{uid}/delete")
    assert page.status_code == 200
    assert "حذف الحساب نهائيًا".encode() in page.data or b"Delete account for good" in page.data
    assert client.post(f"/admin/members/{uid}/delete").status_code == 302
    db.session.expire_all()
    assert db.session.get(User, uid) is None
    assert Notification.query.filter_by(user_id=uid).count() == 0
    assert Enrollment.query.filter_by(user_id=uid).count() == 0
    assert db.session.get(User, other) is not None


def test_account_with_data_can_only_be_deactivated(client, data):
    uid = data["member"]
    db.session.add(Post(author_id=uid, topic_id=data["topic"], body="Hello all"))
    db.session.commit()
    _admin(client, data)
    page = client.get(f"/admin/members/{uid}/delete")
    assert "تعطيله فقط".encode() in page.data or b"only be deactivated" in page.data
    assert client.post(f"/admin/members/{uid}/delete").status_code == 409
    assert client.post(f"/admin/members/{uid}/deactivate").status_code == 302
    assert db.session.get(User, uid).is_active_account is False
    client.post(f"/admin/members/{uid}/deactivate")
    assert db.session.get(User, uid).is_active_account is True


def test_cannot_delete_self_or_last_super_admin(client, data):
    _admin(client, data)
    assert client.post(f"/admin/members/{data['admin']}/delete").status_code == 403
    assert client.post(f"/admin/members/{data['admin']}/deactivate").status_code == 403
    assert db.session.get(User, data["admin"]).is_active_account
    # a second super admin can't remove the only other one either once she's the last
    s2 = make("super2@t.dev", "super_admin", "Second")
    db.session.commit()
    s2_id = s2.id
    assert client.post(f"/admin/members/{s2_id}/delete").status_code == 302   # two supers: allowed
    assert db.session.get(User, s2_id) is None


def test_trainer_delete_keeps_instructor_card(client, data):
    _admin(client, data)
    ins = Instructor.query.filter_by(user_id=data["trainer"]).one()
    assert client.post(f"/admin/members/{data['trainer']}/delete").status_code == 302
    db.session.expire_all()
    assert db.session.get(User, data["trainer"]) is None
    assert db.session.get(Instructor, ins.id).user_id is None
