from datetime import date, timedelta

from app.extensions import db
from app.models import Batch, Enrollment, Program

from .conftest import login


def _form(data, **over):
    base = {"program_id": data["program"], "name": "Level 2 · Batch 1", "start_date": date.today().isoformat(),
            "end_date": (date.today() + timedelta(days=42)).isoformat(), "instructor_id": 0, "capacity": 14,
            "remaining_seats": 5, "schedule_note": "", "meeting_url": "", "status": "open"}
    base.update(over)
    return base


def test_admin_sets_remaining_seats_on_new_batch(app, client, data):
    login(client, "admin@t.dev")
    r = client.post("/admin/batches/new", data=_form(data))
    assert r.status_code == 302
    b = Batch.query.filter_by(name="Level 2 · Batch 1").one()
    assert b.capacity == 14 and b.reserved_seats == 9 and b.seats_left() == 5
    # an enrolment on the platform takes one more seat automatically
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status="pending")); db.session.commit()
    assert b.seats_left() == 4 and b.taken_count() == 10


def test_empty_remaining_means_no_outside_bookings(app, client, data):
    login(client, "admin@t.dev")
    client.post("/admin/batches/new", data=_form(data, remaining_seats=""))
    b = Batch.query.filter_by(name="Level 2 · Batch 1").one()
    assert b.reserved_seats == 0 and b.seats_left() == 14


def test_edit_keeps_platform_enrolments(app, client, data):
    b = db.session.get(Batch, data["batch2"])  # capacity 5
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status="active")); db.session.commit()
    login(client, "admin@t.dev")
    form = _form(data, program_id=b.program_id, name=b.name, capacity=5, remaining_seats=2)
    assert client.post(f"/admin/batches/{b.id}/edit", data=form).status_code == 302
    db.session.refresh(b)
    assert b.reserved_seats == 2 and b.seats_left() == 2
    # 5 seats, 1 member enrolled: at most 4 can be left
    r = client.post(f"/admin/batches/{b.id}/edit", data=dict(form, remaining_seats=5))
    assert r.status_code == 200
    db.session.refresh(b)
    assert b.reserved_seats == 2


def test_edit_form_prefills_remaining(app, client, data):
    b = db.session.get(Batch, data["batch2"])
    b.reserved_seats = 3; db.session.commit()
    login(client, "admin@t.dev")
    html = client.get(f"/admin/batches/{b.id}/edit").get_data(as_text=True)
    assert 'name="remaining_seats"' in html and 'value="2"' in html


def test_outside_bookings_block_enrolment_when_full(app, client, data):
    b = db.session.get(Batch, data["batch2"])
    b.reserved_seats = 5; db.session.commit()
    login(client, "member@t.dev")
    client.post(f"/programs/batch/{b.id}/enroll")
    assert Enrollment.query.filter_by(batch_id=b.id).count() == 0


def test_members_see_remaining_seats_and_contact(app, client, data):
    b = db.session.get(Batch, data["batch2"])  # capacity 5
    b.reserved_seats = 3; db.session.commit()
    client.get("/lang/ar")
    detail = client.get("/programs/debate-club").get_data(as_text=True)
    assert "متبقٍ 2 من أصل 5" in detail and "آخر المقاعد" in detail
    assert "https://t.me/Ibtihaaalll" in detail
    index = client.get("/programs/").get_data(as_text=True)
    assert "المقاعد المتبقية 2 من أصل 5" in index


def test_program_contact_link_override(app, client, data):
    p = db.session.get(Program, data["program"])
    p.contact_url = "t.me/someone_else"; db.session.commit()
    assert p.contact_link() == "https://t.me/someone_else"
    html = client.get("/programs/speaking-course").get_data(as_text=True)
    assert "https://t.me/someone_else" in html


def test_program_contact_link_from_a_handle(app, client, data):
    """The live Batch 6 page had '@Ibtihaaalll' typed in the course form and linked to https://@Ibtihaaalll."""
    p = db.session.get(Program, data["program"])
    for typed, link in (("@Ibtihaaalll", "https://t.me/Ibtihaaalll"), ("https://@Ibtihaaalll", "https://t.me/Ibtihaaalll"),
                        (" someone_else ", "https://t.me/someone_else"), ("wa.me/249123", "https://wa.me/249123"),
                        ("example.com/ask", "https://example.com/ask"), ("https://t.me/+abc", "https://t.me/+abc"),
                        ("call me", "https://t.me/Ibtihaaalll"), ("", "https://t.me/Ibtihaaalll")):
        p.contact_url = typed
        assert p.contact_link() == link, typed
    p.contact_url = "@Ibtihaaalll"; db.session.commit()
    html = client.get("/programs/speaking-course").get_data(as_text=True)
    assert 'href="https://t.me/Ibtihaaalll"' in html and "https://@" not in html
