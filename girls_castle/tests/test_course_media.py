"""Course content kept only on the platform: chunked uploads, permission-checked playback, the Telegram importer
and trainer signatures on certificates."""
import io
import json

import pytest
from PIL import Image, ImageDraw

from app.extensions import db
from app.models import (Program, CourseModule, Lesson, LessonFile, Enrollment, Instructor, Certificate, TelegramImport)
from app.telegram_import import parse_export, group_items, HOLD_DATE
from tests.conftest import login


@pytest.fixture
def media_app(app, tmp_path):
    app.config.update(UPLOAD_FOLDER=str(tmp_path / "uploads"), MEDIA_SYNC=True, MEDIA_CHUNK_MB=1)
    return app


def _pdf_bytes(pages=2):
    imgs = [Image.new("RGB", (300, 400), (255, 255, 255)) for _ in range(pages)]
    for n, im in enumerate(imgs):
        ImageDraw.Draw(im).text((20, 20), f"Page {n + 1}", fill=(0, 0, 0))
    buf = io.BytesIO()
    imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


def _png_bytes(color=(200, 40, 40)):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "PNG")
    return buf.getvalue()


def _lesson(data, released=True):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="Week 1", title_ar="الأسبوع 1", position=1)
    ls = Lesson(module=m, title_en="Lesson 1", title_ar="الدرس 1", kind="reading", position=1)
    if not released:
        ls.publish_at = HOLD_DATE
    db.session.add_all([m, ls])
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active"))
    db.session.commit()
    return ls.id


def _upload(client, lesson_id, name, raw, file_id=None, chunk=1024 * 1024):
    r = client.post("/admin/media/init", json={"lesson_id": lesson_id, "filename": name, "size": len(raw), "file_id": file_id})
    assert r.status_code == 200, r.get_json()
    uid = r.get_json()["upload_id"]
    off = 0
    while off < len(raw):
        piece = raw[off:off + chunk]
        r = client.post(f"/admin/media/up/{uid}?offset={off}", data=piece, content_type="application/octet-stream")
        assert r.status_code == 200
        off = r.get_json()["received"]
    r = client.post(f"/admin/media/up/{uid}/complete")
    assert r.status_code == 200
    return r.get_json()["file"]


def test_pdf_upload_becomes_pages_only_for_enrolled_members(media_app, client, data):
    lid = _lesson(data)
    login(client, "admin@t.dev")
    f = _upload(client, lid, "Grammar notes.pdf", _pdf_bytes(2))
    assert f["status"] == "ready" and f["pages"] == 2
    client.post("/auth/logout")

    login(client, "member@t.dev")
    page = client.get(f"/courses/lesson/{lid}").get_data(as_text=True)
    assert f"/courses/file/{f['id']}/page/1" in page and "Sara Member" in page          # watermark carries her name
    r = client.get(f"/courses/file/{f['id']}/page/2")
    assert r.status_code == 200 and r.mimetype == "image/webp" and "private" in r.headers["Cache-Control"]
    assert client.get(f"/courses/file/{f['id']}/page/3").status_code == 404
    assert client.get(f"/courses/file/{f['id']}").status_code == 403                    # no original PDF for members
    assert client.get(f"/courses/file/{f['id']}?dl=1").status_code == 403
    client.post("/auth/logout")

    login(client, "member2@t.dev")                                                       # not enrolled in this course
    assert client.get(f"/courses/file/{f['id']}/page/1").status_code == 403
    client.post("/auth/logout")
    assert client.get(f"/courses/file/{f['id']}/page/1").status_code in (302, 401)       # signed out


def test_unreleased_lesson_files_are_hidden_from_members(media_app, client, data):
    lid = _lesson(data, released=False)
    login(client, "admin@t.dev")
    f = _upload(client, lid, "pic.png", _png_bytes())
    assert f["status"] == "ready"
    assert client.get(f"/courses/file/{f['id']}").status_code == 200                     # trainers can preview
    client.post("/auth/logout")
    login(client, "member@t.dev")
    assert client.get(f"/courses/file/{f['id']}").status_code == 404


def test_disguised_file_is_refused_and_resume_offset(media_app, client, data):
    lid = _lesson(data)
    login(client, "admin@t.dev")
    f = _upload(client, lid, "lesson.mp4", b"this is not a video at all, just text" * 10)
    assert f["status"] == "failed" and f["error"]
    assert client.post("/admin/media/init", json={"lesson_id": lid, "filename": "virus.exe", "size": 10}).status_code == 400
    # a chunk sent at the wrong offset is answered with where to resume
    uid = client.post("/admin/media/init", json={"lesson_id": lid, "filename": "a.png", "size": 500}).get_json()["upload_id"]
    r = client.post(f"/admin/media/up/{uid}?offset=100", data=b"x" * 50, content_type="application/octet-stream")
    assert r.status_code == 409 and r.get_json()["received"] == 0
    client.post("/auth/logout")
    login(client, "trainer2@t.dev")                                                      # trainer of another course
    assert client.get(f"/admin/media/up/{uid}").status_code == 403
    assert client.post("/admin/media/init", json={"lesson_id": lid, "filename": "a.png", "size": 10}).status_code == 403


def _export():
    return {"name": "Speaking Course Channel", "type": "private_channel", "messages": [
        {"id": 1, "type": "service", "date": "2026-10-01T09:00:00", "action": "create_channel"},
        {"id": 2, "type": "message", "date": "2026-10-01T10:00:00",
         "text": [{"type": "bold", "text": "Lesson 1: Introductions"}, "\nPractise saying your name."]},
        {"id": 3, "type": "message", "date": "2026-10-01T10:02:00", "text": "", "photo": "photos/photo_1.jpg"},
        {"id": 4, "type": "message", "date": "2026-10-02T10:00:00", "text": "Homework: record yourself",
         "file": "voice_messages/audio_1.ogg", "media_type": "voice_message", "mime_type": "audio/ogg", "duration_seconds": 40},
        {"id": 5, "type": "message", "date": "2026-10-03T10:00:00", "text": "", "file": "stickers/sticker.webp", "media_type": "sticker"},
        {"id": 6, "type": "message", "date": "2026-10-04T10:00:00", "text": "Big video",
         "file": "(File exceeds maximum size. Change data exporting settings to download.)", "media_type": "video_file",
         "mime_type": "video/mp4"},
    ]}


def test_telegram_export_parsing_and_grouping():
    parsed = parse_export(json.dumps(_export()).encode())
    assert parsed["name"] == "Speaking Course Channel" and len(parsed["items"]) == 4     # service + sticker skipped
    groups = group_items(parsed["items"])
    assert len(groups) == 3 and [f["kind"] for f in groups[0]["files"]] == ["image"]      # photo joined its post
    assert groups[2]["files"][0]["excluded"] is True
    with pytest.raises(ValueError):
        parse_export(b"{not json")


def test_telegram_import_creates_held_lessons_then_files_upload(media_app, client, data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active"))
    db.session.commit()
    login(client, "admin@t.dev")
    r = client.post(f"/admin/programs/{data['program']}/telegram",
                    data={"export": (io.BytesIO(json.dumps(_export()).encode()), "result.json")},
                    content_type="multipart/form-data")
    imp = TelegramImport.query.one()
    assert r.headers["Location"].endswith(f"/admin/telegram/{imp.id}")
    page = client.get(f"/admin/telegram/{imp.id}").get_data(as_text=True)
    assert "Lesson 1: Introductions" in page
    r = client.post(f"/admin/telegram/{imp.id}", data={"include": ["0", "1", "2"], "module_id": "new",
                                                        "new_module_ar": "القناة", "new_module_en": "Channel", "release": "hold"})
    assert r.status_code == 302
    lessons = Lesson.query.order_by(Lesson.position).all()
    assert [ls.title_en for ls in lessons] == ["Lesson 1: Introductions", "Homework: record yourself", "Big video"]
    assert all(ls.is_held() for ls in lessons) and lessons[1].kind == "task" and lessons[2].kind == "video"
    photo = LessonFile.query.filter_by(source_ref="photos/photo_1.jpg").one()
    assert photo.status == "missing" and LessonFile.query.filter_by(error="tgi.not_in_export").count() == 1
    media = client.get(f"/admin/telegram/{imp.id}/media").get_data(as_text=True)
    assert 'data-ref="photos/photo_1.jpg"' in media
    f = _upload(client, lessons[0].id, "photo_1.jpg", _jpeg_bytes(), file_id=photo.id)
    assert f["status"] == "ready" and f["id"] == photo.id
    client.post("/auth/logout")
    login(client, "member@t.dev")
    assert client.get(f"/courses/file/{photo.id}").status_code == 404                    # held: not visible yet
    lessons[0].publish_at = None
    db.session.commit()
    r = client.get(f"/courses/file/{photo.id}")
    assert r.status_code == 200 and r.mimetype == "image/webp"


def _jpeg_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), (120, 30, 40)).save(buf, "JPEG")
    return buf.getvalue()


def _signature_png():
    im = Image.new("RGB", (600, 240), (250, 250, 248))
    d = ImageDraw.Draw(im)
    d.line([(60, 160), (160, 70), (240, 170), (330, 80), (420, 150), (520, 90)], fill=(20, 20, 60), width=7)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_signature_upload_and_certificate(media_app, client, data):
    ins = Instructor.query.filter_by(display_name="Trainer").one()
    other = Instructor.query.filter_by(display_name="Other").one()
    login(client, "trainer@t.dev")
    r = client.post("/admin/signatures", data={"action": "upload", "instructor_id": other.id,
                                               "signature": (io.BytesIO(_signature_png()), "s.png"), "consent": "1"},
                    content_type="multipart/form-data")
    assert r.status_code == 403                                                          # not her signature
    r = client.post("/admin/signatures", data={"action": "upload", "instructor_id": ins.id,
                                               "signature": (io.BytesIO(_signature_png()), "s.png")},
                    content_type="multipart/form-data")
    assert db.session.get(Instructor, ins.id).signature_at is None                       # consent is required
    client.post("/admin/signatures", data={"action": "upload", "instructor_id": ins.id, "consent": "1",
                                           "signature": (io.BytesIO(_signature_png()), "s.png")},
                content_type="multipart/form-data")
    db.session.expire_all()
    png = db.session.get(Instructor, ins.id).signature
    sig = Image.open(io.BytesIO(png))
    assert sig.mode == "RGBA" and sig.getpixel((0, 0))[3] == 0                           # paper made transparent
    client.post("/auth/logout")

    cert = Certificate(user_id=data["member"], batch_id=data["batch"], program_id=data["program"], code="GC-TEST-0001",
                       name="Sara Member", signer_id=ins.id)
    db.session.add(cert)
    db.session.commit()
    page = client.get("/certificate/GC-TEST-0001").get_data(as_text=True)
    assert "/certificate/GC-TEST-0001/signature/trainer.png" in page
    r = client.get("/certificate/GC-TEST-0001/signature/trainer.png")
    assert r.status_code == 200 and r.data == png
    assert client.get(f"/admin/signatures/{ins.id}.png").status_code in (302, 401, 403)  # no direct public access
    cert.revoked = True
    db.session.commit()
    assert client.get("/certificate/GC-TEST-0001/signature/trainer.png").status_code == 404


def test_bad_signature_picture_is_refused(media_app, client, data):
    ins = Instructor.query.filter_by(display_name="Trainer").one()
    login(client, "admin@t.dev")
    blank = io.BytesIO()
    Image.new("RGB", (300, 100), (255, 255, 255)).save(blank, "PNG")
    for payload in (blank.getvalue(), b"not an image"):
        client.post("/admin/signatures", data={"action": "upload", "instructor_id": ins.id, "consent": "1",
                                               "signature": (io.BytesIO(payload), "s.png")}, content_type="multipart/form-data")
    assert db.session.get(Instructor, ins.id).signature_at is None


def test_new_lesson_saves_as_json_then_takes_a_picture_and_a_pdf(media_app, client, data):
    """Course content page: the "add picture / file" buttons on a NEW lesson save the form first (lesson-form.js)."""
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="Week 1", title_ar="الأسبوع 1", position=1)
    db.session.add(m)
    db.session.commit()
    login(client, "admin@t.dev")
    page = client.get(f"/admin/programs/{p.id}/content")
    assert b'data-prepare="lessonPrepare"' in page.data and b"lesson-form.js" in page.data
    form = {"action": "lesson", "lesson_id": "", "module_id": m.id, "kind": "task",
            "title_en": "Describe a picture", "title_ar": "صفي الصورة", "video_url": "https://drive.google.com/file/d/x"}
    bad = client.post(f"/admin/programs/{p.id}/content", data=dict(form, title_ar=""), headers={"Accept": "application/json"})
    assert bad.status_code == 400 and bad.get_json()["ok"] is False
    r = client.post(f"/admin/programs/{p.id}/content", data=form, headers={"Accept": "application/json"})
    assert r.status_code == 200 and r.get_json()["ok"]
    lid = r.get_json()["id"]
    assert _upload(client, lid, "picture.png", _png_bytes())["status"] == "ready"
    assert _upload(client, lid, "notes.pdf", _pdf_bytes())["status"] == "ready"
    # saving again with the id the page now holds edits the same lesson, no duplicate
    client.post(f"/admin/programs/{p.id}/content", data=dict(form, lesson_id=lid), headers={"Accept": "application/json"})
    assert Lesson.query.filter_by(title_en="Describe a picture").count() == 1
    assert {f.kind for f in db.session.get(Lesson, lid).files} == {"image", "pdf"}
    edit = client.get(f"/admin/programs/{p.id}/content?edit={lid}")
    assert "🖼️".encode() in edit.data and b"notes.pdf" in edit.data
