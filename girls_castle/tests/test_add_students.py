"""Admins (any batch) and the batch's own trainer add chosen members to a Tower 1 batch (app/admin/add_students.py)."""
from app.extensions import db
from app.models import Enrollment, Notification, Batch
from tests.test_voice import Fresh, login


def test_admin_searches_and_adds_members_confirmed(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    page = a.get(f"/admin/batches/{data['batch']}/add-students?q=Sara&lang=en").get_data(as_text=True)
    assert "Sara Member" in page and "Mona Member" not in page
    r = a.post(f"/admin/batches/{data['batch']}/add-students",
               data={"user_id": [data["member"], data["member2"]], "status": "active"})
    assert r.status_code == 302
    seats = {e.user_id: e.status for e in Enrollment.query.filter_by(batch_id=data["batch"])}
    assert seats == {data["member"]: "active", data["member2"]: "active"}
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.course_opened").count() == 1
    # the member now has the course in "My courses" and its content opens
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    assert "Speaking Course" in c.get("/courses/mine?lang=en").get_data(as_text=True)
    # already enrolled members are no longer offered
    page = a.get(f"/admin/batches/{data['batch']}/add-students?lang=en").get_data(as_text=True)
    assert "Sara Member" not in page


def test_waiting_for_payment_seat(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    a.post(f"/admin/batches/{data['batch2']}/add-students", data={"user_id": [data["member"]], "status": "pending"})
    e = Enrollment.query.filter_by(user_id=data["member"], batch_id=data["batch2"]).one()
    assert e.status == "pending"
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    assert "Waiting for payment confirmation" in c.get("/courses/mine?lang=en").get_data(as_text=True)
    assert c.get("/courses/debate-club").status_code == 302          # no content before payment


def test_trainer_only_for_her_own_batch(app, data):
    t = Fresh(app.test_client()); login(t, "trainer@t.dev")
    assert t.get(f"/admin/batches/{data['batch']}/add-students").status_code == 200    # she teaches batch 1
    assert t.get(f"/admin/batches/{data['batch2']}/add-students").status_code == 403   # the other trainer's batch
    t.post(f"/admin/batches/{data['batch2']}/add-students", data={"user_id": [data["member"]], "status": "active"})
    assert Enrollment.query.filter_by(batch_id=data["batch2"]).count() == 0
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    assert m.get(f"/admin/batches/{data['batch']}/add-students").status_code in (302, 403)


def test_staff_cannot_be_added_and_bad_status_refused(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    a.post(f"/admin/batches/{data['batch']}/add-students", data={"user_id": [data["trainer"]], "status": "active"})
    assert Enrollment.query.count() == 0
    assert a.post(f"/admin/batches/{data['batch']}/add-students",
                  data={"user_id": [data["member"]], "status": "completed"}).status_code == 400
