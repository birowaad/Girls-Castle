"""Files attached to events and session rooms: who attaches, who opens, what is accepted, and when they are deleted."""
import io
import os
import zipfile
from datetime import timedelta

import pytest
from PIL import Image

from app.extensions import db
from app.models import Enrollment, Event, PAID_ENROLLMENT, PracticeRoom, RoomFile, User
from app.models.base import utcnow
from app.practice.files import MAX_FILES, purge_old
from tests.test_voice import Fresh, login
from tests.test_event_edit import _ev, _soon

PDF = b"%PDF-1.4\n" + b"x" * 300
AJAX = {"X-Requested-With": "fetch"}


@pytest.fixture(autouse=True)
def folder(app, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    return tmp_path / "course"


def _as(app, email):
    c = Fresh(app.test_client())
    login(c, email)
    return c


def _send(client, room_id, name="worksheet.pdf", raw=PDF, headers=AJAX, **form):
    return client.post(f"/practice/room/{room_id}/files", data={"file": (io.BytesIO(raw), name), **form}, headers=headers)


def _zip(member):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(member, "<x/>")
    return out.getvalue()


def test_host_attaches_and_only_attendees_open(app, data, folder):
    ev = _ev(data["member"], _soon())
    host, guest = _as(app, "member@t.dev"), _as(app, "member2@t.dev")
    page = f"/events/{ev.id}"
    assert "data-f-add" in host.get(page).get_data(as_text=True)
    assert _send(guest, ev.room_id).status_code == 403
    # the plain form (no script) goes back to the event
    r = _send(host, ev.room_id, "ورقة العمل.pdf", headers={}, **{"from": "event"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"{page}#files")
    f = RoomFile.query.one()
    url = f"/practice/room/{ev.room_id}/files/{f.id}"
    assert f.name == "ورقة العمل.pdf" and (folder / f.key).read_bytes() == PDF
    assert url in host.get(page).get_data(as_text=True)
    # not booked yet: she sees that there is a file, not its name or link
    html = guest.get(page).get_data(as_text=True)
    assert 'id="files"' in html and url not in html and f.name not in html and "data-f-add" not in html
    assert guest.get(url).status_code == 403 and guest.get(f"/practice/room/{ev.room_id}/files").status_code == 403
    assert "/auth/login" in Fresh(app.test_client()).get(url).headers["Location"]
    guest.post(f"/events/{ev.id}/rsvp", data={"action": "join"})
    got = guest.get(url)
    assert got.data == PDF and got.mimetype == "application/pdf" and "private" in got.headers["Cache-Control"]
    assert url in guest.get(page).get_data(as_text=True)
    assert guest.post(url + "/delete").status_code == 403 and RoomFile.query.count() == 1
    # a member who lost her access loses the files too
    u = db.session.get(User, data["member2"])
    if hasattr(u, "trial_ends_at"):
        u.trial_ends_at = utcnow() - timedelta(days=1); db.session.commit()
        if not u.has_full_access:
            assert guest.get(url).status_code == 403


def test_room_page_shows_files_and_the_poll_announces_them(app, data):
    ev = _ev(data["member"], utcnow())
    host, guest = _as(app, "member@t.dev"), _as(app, "member2@t.dev")
    room = f"/practice/room/{ev.room_id}"
    assert 'id="files"' in guest.get(room).get_data(as_text=True)          # joins the room
    before = guest.get(room + "/messages").get_json()["files"]
    added = _send(host, ev.room_id).get_json()
    now = guest.get(room + "/messages").get_json()["files"]
    assert before != now == added["v"] and "data-f-del" in added["html"]
    listed = guest.get(room + "/files").get_json()
    assert listed["n"] == 1 and "worksheet.pdf" in listed["html"] and "data-f-del" not in listed["html"]
    # breakout rooms share the main room's files
    sub = PracticeRoom(title="B", host_id=data["member"], parent_id=ev.room_id)
    db.session.add(sub); db.session.commit()
    assert "worksheet.pdf" in guest.get(f"/practice/room/{sub.id}").get_data(as_text=True)
    assert guest.get(f"/practice/room/{sub.id}/messages").get_json()["files"] == now
    f = RoomFile.query.one()
    gone = host.post(f"{room}/files/{f.id}/delete", headers=AJAX).get_json()
    assert gone["n"] == 0 and RoomFile.query.count() == 0


def test_what_is_accepted(app, data, folder):
    ev = _ev(data["member"], _soon())
    host = _as(app, "member@t.dev")
    for name, raw in (("a.html", b"<script>"), ("a.svg", b"<svg/>"), ("a.docm", _zip("word/x")), ("a", PDF),
                      ("a.pdf", b"<html>"), ("a.docx", PDF), ("a.docx", _zip("xl/x.xml")), ("a.png", b"nope"),
                      ("a.pdf", b"%PDF-" + b"x" * (9 * 1024 * 1024))):
        r = _send(host, ev.room_id, name, raw)
        assert r.status_code == 400 and r.get_json()["error"], name
    assert RoomFile.query.count() == 0 and not (folder.exists() and os.listdir(folder))
    assert host.post(f"/practice/room/{ev.room_id}/files", headers=AJAX).status_code == 400
    # a phone photo gets smaller, turns the right way and loses its metadata
    img, out = Image.new("RGB", (3000, 1500), "red"), io.BytesIO()
    exif = Image.Exif(); exif[0x0112] = 6; exif[0x010F] = "SecretPhone"
    img.save(out, "JPEG", exif=exif)
    assert _send(host, ev.room_id, "../../photo.JPEG", out.getvalue()).status_code == 200
    f = RoomFile.query.one()
    raw = (folder / f.key).read_bytes()
    assert f.name == "photo.jpg" and Image.open(io.BytesIO(raw)).size == (900, 1800) and b"SecretPhone" not in raw
    for name, member in (("a.docx", "word/d.xml"), ("a.pptx", "ppt/d.xml"), ("a.xlsx", "xl/d.xml")):
        assert _send(host, ev.room_id, name, _zip(member)).status_code == 200
    doc = RoomFile.query.filter_by(ext="docx").one()
    assert host.get(f"/practice/room/{ev.room_id}/files/{doc.id}").headers["Content-Disposition"].startswith("attachment")
    for _ in range(MAX_FILES - 4):
        assert _send(host, ev.room_id).status_code == 200
    assert _send(host, ev.room_id).status_code == 400 and RoomFile.query.count() == MAX_FILES


def test_files_stay_with_their_own_room(app, data):
    a, b = _ev(data["member"], _soon()), _ev(data["member2"], _soon(4))
    host, other = _as(app, "member@t.dev"), _as(app, "member2@t.dev")
    _send(host, a.room_id)
    f = RoomFile.query.one()
    assert other.get(f"/practice/room/{b.room_id}/files/{f.id}").status_code == 404
    assert other.post(f"/practice/room/{b.room_id}/files/{f.id}/delete").status_code == 404
    assert _send(_as(app, "trainer@t.dev"), a.room_id).status_code == 200       # trainers and staff help the host


def test_cancelling_the_event_deletes_its_files(app, data, folder):
    ev = _ev(data["member"], _soon())
    host = _as(app, "member@t.dev")
    _send(host, ev.room_id)
    assert len(os.listdir(folder)) == 1
    host.post(f"/events/{ev.id}/delete")
    assert RoomFile.query.count() == 0 and os.listdir(folder) == []


def test_old_files_of_ordinary_rooms_are_purged(app, data, folder):
    ev = _ev(data["member"], _soon())
    room = PracticeRoom(title="Talk", host_id=data["member"], is_open=False)
    live = PracticeRoom(title="Open", host_id=data["member"])
    db.session.add_all([room, live]); db.session.commit()
    ev.room.is_open = False
    host = _as(app, "member@t.dev")
    for r in (ev.room, room, live):
        assert _send(host, r.id).status_code == 200
    assert purge_old() == 0
    assert purge_old(utcnow() + timedelta(days=31)) == 1
    assert {f.room_id for f in RoomFile.query} == {ev.room_id, live.id} and len(os.listdir(folder)) == 2


def test_students_of_the_events_batch_open_without_booking(app, data):
    ev = _ev(data["admin"], _soon(), batch_id=data["batch"])
    _send(_as(app, "admin@t.dev"), ev.room_id)
    url = f"/practice/room/{ev.room_id}/files/{RoomFile.query.one().id}"
    student = _as(app, "member2@t.dev")
    assert student.get(url).status_code == 403
    db.session.add(Enrollment(user_id=data["member2"], batch_id=data["batch"], status=PAID_ENROLLMENT[0])); db.session.commit()
    assert student.get(url).status_code == 200 and url in student.get(f"/events/{ev.id}").get_data(as_text=True)


def test_file_in_the_schedule_and_edit_forms(app, data, folder):
    host = _as(app, "member@t.dev")
    page = host.get("/events/").get_data(as_text=True)
    assert 'id="ev-file"' in page and 'enctype="multipart/form-data"' in page
    start = _soon()

    def form(**kw):
        return {"title": "Series", "tzo": "0", "duration": "30", "starts_at": start.strftime("%Y-%m-%dT%H:%M"), **kw}
    host.post("/events/new", data=form(repeat_days="0123456"[start.weekday()], repeat_until=(start + timedelta(days=15)).date().isoformat(),
                                       file=(io.BytesIO(PDF), "plan.pdf")))
    evs = Event.query.order_by(Event.starts_at).all()
    assert len(evs) == 3 and all([f.name for f in e.room.files] == ["plan.pdf"] for e in evs)
    assert len(os.listdir(folder)) == 1                                   # one stored copy for the whole series
    # deleting it on one date, or cancelling a date, leaves it for the others
    a, b, c = evs
    host.post(f"/practice/room/{a.room_id}/files/{a.room.files[0].id}/delete")
    host.post(f"/events/{b.id}/delete")
    assert len(os.listdir(folder)) == 1
    assert host.get(f"/practice/room/{c.room_id}/files/{RoomFile.query.one().id}").data == PDF
    assert 'id="ev-file"' in host.get(f"/events/{a.id}/edit").get_data(as_text=True)
    host.post(f"/events/{a.id}/edit", data=form(scope="series", file=(io.BytesIO(PDF), "more.pdf")))
    assert [[f.name for f in e.room.files] for e in (a, c)] == [["more.pdf"], ["plan.pdf", "more.pdf"]]
    host.post(f"/events/{a.id}/delete", data={"scope": "series"})
    assert os.listdir(folder) == []
    # a refused file does not lose the event
    r = host.post("/events/new", data=form(title="Kept", file=(io.BytesIO(b"x"), "a.exe")), follow_redirects=True)
    assert "the file was not attached" in r.get_data(as_text=True) and not Event.query.filter_by(title="Kept").one().room.files
    host.post("/events/new", data=form(title="No file"))
    assert Event.query.filter_by(title="No file").count() == 1 and RoomFile.query.count() == 0
