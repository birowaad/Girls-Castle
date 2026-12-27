"""A batch's own offer: % off the seat, shown on the course pages and kept on seats asked for while it was on."""
from datetime import date

from app import contest
from app.extensions import db
from app.models import Batch, ContestAward, Enrollment
from tests.conftest import login
from tests.test_batch_seats import _form


def _offer(data, price=25, pct=20):
    b = db.session.get(Batch, data["batch2"])
    b.price, b.discount_percent = price, pct
    db.session.commit()
    return b


def _edit(client, data, b, **over):
    return client.post(f"/admin/batches/{b.id}/edit", data=_form(data, program_id=b.program_id, name=b.name, capacity=5,
                                                               remaining_seats="", **over))


def test_admin_sets_and_ends_the_offer(app, client, data):
    b = db.session.get(Batch, data["batch2"])
    e = Enrollment(user_id=data["member"], batch_id=b.id, status="pending")
    db.session.add(e); db.session.commit()
    login(client, "admin@t.dev")
    assert _edit(client, data, b, price="30", discount_percent="20").status_code == 302
    db.session.refresh(b); db.session.refresh(e)
    assert b.price_after(b.discount_percent) == 24 and e.discount_percent == 20   # waiting members get it too
    assert _edit(client, data, b, price="30", discount_percent="120").status_code == 200   # refused
    assert _edit(client, data, b, price="", discount_percent="").status_code == 302
    db.session.refresh(b); db.session.refresh(e)
    assert b.price is None and b.discount_percent == 0
    assert e.discount_percent == 20      # the seat she asked for during the offer keeps it


def test_course_pages_show_old_and_new_price(app, client, data):
    _offer(data)
    client.get("/lang/ar")
    for url in ("/programs/debate-club", "/programs/"):
        html = client.get(url).get_data(as_text=True)
        assert "$25" in html and "$20" in html and "خصم 20%" in html and "<del" in html


def test_without_a_price_only_the_percentage_shows(app, client, data):
    _offer(data, price=None)
    client.get("/lang/ar")
    html = client.get("/programs/debate-club").get_data(as_text=True)
    assert "خصم 20%" in html and "<del" not in html
    _offer(data, price=None, pct=0)
    assert "سعر المقعد" not in client.get("/programs/debate-club").get_data(as_text=True)


def test_offer_does_not_add_to_a_contest_code(app, client, data):
    b = _offer(data)
    a = ContestAward(user_id=data["member"], tower=2, week_start=date.today(), percent=20, code="GC20-TESTA", status="issued")
    db.session.add(a); db.session.commit()
    login(client, "member@t.dev")
    client.post(f"/programs/batch/{b.id}/enroll")
    e = Enrollment.query.filter_by(user_id=data["member"], batch_id=b.id).one()
    assert e.discount_percent == 20 and a.status == "issued"      # her code stays for a later course
    b.discount_percent = 0; db.session.commit()
    assert contest.apply_to_pending(a) is None      # not spent on a seat that already has 20% off
    assert "$20" in client.get("/programs/debate-club").get_data(as_text=True)
