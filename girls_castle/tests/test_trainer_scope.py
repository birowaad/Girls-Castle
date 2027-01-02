"""A trainer sees, marks and certifies only the students of her own batches (app/admin/routes.py _own_students): another
batch of the same course is closed to her, on every page and by typed address. The admins see everyone."""
import json
from datetime import date, timedelta

import pytest

from app.extensions import db
from app.models import (Batch, Certificate, Challenge, ChallengeEntry, CourseModule, Enrollment, Instructor, Lesson,
                        LessonProgress, Notification, PlacementAttempt, Program, TaskCheer)
from app.models.base import utcnow
from .conftest import login


def _as(client, who):
    client.post("/auth/logout")
    login(client, f"{who}@t.dev")


@pytest.fixture
def two(app, data):
    """One course with two batches: Sara is in trainer's batch, Mona in trainer2's, and each sent a task."""
    other = Instructor.query.filter_by(display_name="Other").one()
    b = Batch(program_id=data["program"], name="Batch 2", start_date=date.today(), capacity=5, status="open",
              end_date=date.today() + timedelta(days=30), instructor=other)
    m = CourseModule(program_id=data["program"], title_en="M", title_ar="م", position=1)
    ls = Lesson(module=m, title_en="Talk", title_ar="حديث", kind="assignment", position=1, review_mode="teacher", slot="presentation",
                week_no=1, publish_at=utcnow() - timedelta(minutes=1))
    db.session.add_all([b, m, ls]); db.session.flush()
    db.session.add_all([Enrollment(user_id=data["member"], batch_id=data["batch"], status="active"),
                        Enrollment(user_id=data["member2"], batch_id=b.id, status="active")])
    sent = {}
    for who in ("member", "member2"):
        sent[who] = LessonProgress(user_id=data[who], lesson_id=ls.id, status="completed", completed_at=utcnow(),
                                   submission=f"answer of {who}", audio_key=f"{who}.webm")
        db.session.add(sent[who])
    db.session.commit()
    return {**data, "other_batch": b.id, "sara": sent["member"].id, "mona": sent["member2"].id, "lesson": ls.id}


PAGES = ("grading", "daily", "done", "summaries?batch=", "course-progress")


def _pages(two):
    return [f"/admin/programs/{two['program']}/{p}" for p in PAGES]


def test_course_pages_show_only_her_batch(app, client, two):
    for who, sees, hidden in (("trainer", "Sara Member", "Mona Member"), ("trainer2", "Mona Member", "Sara Member")):
        _as(client, who)
        for url in _pages(two):
            r = client.get(url)
            html = r.get_data(as_text=True)
            assert r.status_code == 200 and sees in html and hidden not in html, (who, url)
    _as(client, "trainer")
    for page in ("daily", "done", "summaries"):        # typing the other batch's number opens nothing of it
        html = client.get(f"/admin/programs/{two['program']}/{page}?batch={two['other_batch']}").get_data(as_text=True)
        assert "Mona Member" not in html and "Batch 2" not in html, page
    csv = client.get(f"/admin/programs/{two['program']}/done?format=csv").get_data(as_text=True)
    assert "Sara" in csv and "Mona" not in csv
    _as(client, "admin")
    for url in _pages(two):
        html = client.get(url).get_data(as_text=True)
        assert "Sara Member" in html and "Mona Member" in html, url


def test_she_cannot_mark_hear_delete_or_cheer_another_batch(app, client, two):
    _as(client, "trainer")
    grade = f"/admin/programs/{two['program']}/grading"
    assert client.post(grade, data={"progress_id": two["mona"], "score": 10}).status_code == 403
    assert client.get(f"/courses/recording/{two['mona']}").status_code == 404
    assert client.get(f"/admin/recordings/{two['mona']}/delete").status_code == 403
    assert client.post(f"/admin/cheer/task/{two['mona']}", data={"kind": "heart"}).status_code == 403
    assert db.session.get(LessonProgress, two["mona"]).teacher_score is None and TaskCheer.query.count() == 0
    assert client.post(grade, data={"progress_id": two["sara"], "score": 90}).status_code == 302
    assert db.session.get(LessonProgress, two["sara"]).teacher_score == 90


def test_partner_pairs_belong_to_the_batch_trainer(app, client, two):
    from app.courses import week_plan as wp
    p = db.session.get(Program, two["program"])
    wp.store(p, {**wp.load(p), "batch_id": two["batch"]}); db.session.commit()
    _as(client, "trainer2")
    assert client.get(f"/admin/programs/{p.id}/partners").status_code == 403
    _as(client, "trainer")
    assert client.get(f"/admin/programs/{p.id}/partners").status_code != 403


def test_certificates(app, client, two):
    def issue(email, program=two["program"]):
        client.post("/admin/certificates", data={"action": "issue", "email": email, "program_id": program})
        return Certificate.query.count()
    _as(client, "trainer")
    debate = Program.query.filter_by(slug="debate-club").one().id
    assert issue("member2@t.dev") == 0 and issue("member@t.dev", debate) == 0
    assert issue("member@t.dev") == 1
    cert = Certificate.query.one()
    _as(client, "trainer2")
    page = client.get("/admin/certificates").get_data(as_text=True)
    assert cert.code not in page and "member@t.dev" not in page
    assert client.post("/admin/certificates", data={"action": "revoke", "cert_id": cert.id}).status_code == 403
    assert not db.session.get(Certificate, cert.id).revoked
    _as(client, "admin")
    assert cert.code in client.get("/admin/certificates").get_data(as_text=True)
    assert issue("member2@t.dev") == 2
    client.post("/admin/certificates", data={"action": "revoke", "cert_id": cert.id})
    assert db.session.get(Certificate, cert.id).revoked


@pytest.mark.parametrize("status", ["cancelled", "pending"])
def test_no_certificate_without_a_confirmed_seat(app, client, two, status):
    Enrollment.query.filter_by(user_id=two["member"]).one().status = status; db.session.commit()
    _as(client, "trainer")
    client.post("/admin/certificates", data={"action": "issue", "email": "member@t.dev", "program_id": two["program"]})
    assert Certificate.query.count() == 0


def test_a_cancelled_seat_is_not_her_student(app, client, two):
    Enrollment.query.filter_by(user_id=two["member"]).one().status = "cancelled"; db.session.commit()
    _as(client, "trainer")
    assert client.get(f"/courses/recording/{two['sara']}").status_code == 404


def test_placement_tests(app, client, two):
    ids = {}
    for who in ("member", "member2"):
        a = PlacementAttempt(user_id=two[who], quiz_score=0, speaking_score=50, total=50, suggested_level="B1-B2",
                             status="submitted", details=json.dumps({"tasks": []}))
        db.session.add(a); db.session.commit(); ids[who] = a.id
    marks = {"fluency": 3, "pronunciation": 3, "grammar": 3, "vocabulary": 3, "level": "auto"}
    _as(client, "trainer")
    page = client.get("/admin/placements").get_data(as_text=True)
    assert "Sara Member" in page and "Mona Member" not in page
    assert client.get(f"/placement/result/{ids['member']}").status_code == 200
    assert client.get(f"/placement/result/{ids['member2']}").status_code == 403
    assert client.get(f"/placement/audio/{ids['member2']}/0").status_code == 403
    assert client.post(f"/admin/placements/{ids['member2']}/confirm", data=marks).status_code == 403
    assert client.post(f"/admin/placements/{ids['member']}/confirm", data=marks).status_code == 302
    assert db.session.get(PlacementAttempt, ids["member"]).status == "confirmed"
    _as(client, "admin")
    assert "Mona Member" in client.get("/admin/placements").get_data(as_text=True)


def test_course_challenge_answers(app, client, two):
    c = Challenge(title_ar="ت", title_en="C", skill="speaking", period="weekly", program_id=two["program"], is_published=True,
                  starts_on=date.today(), ends_on=date.today() + timedelta(days=6))
    db.session.add(c); db.session.flush()
    e = ChallengeEntry(challenge_id=c.id, user_id=two["member2"], status="done", answer="private words", done_at=utcnow())
    db.session.add(e); db.session.commit()
    cid, eid = c.id, e.id
    for who, ok in (("trainer", False), ("trainer2", True)):
        _as(client, who)
        assert ("private words" in client.get(f"/learning/challenges/{cid}").get_data(as_text=True)) is ok
        assert client.post(f"/admin/challenges/entry/{eid}/review", data={"feedback": "x"}).status_code == (302 if ok else 403)


def test_who_is_told_about_a_sent_task(app, client, two):
    from flask_login import login_user
    from app.courses.routes import _tell_trainers
    from app.models import User

    def told():
        with app.test_request_context():
            login_user(db.session.get(User, two["member2"]))
            _tell_trainers(db.session.get(Lesson, two["lesson"]), db.session.get(LessonProgress, two["mona"]))
        ids = {n.user_id for n in Notification.query.filter_by(message_key="notif.task_to_grade")}
        Notification.query.delete(); db.session.commit()
        return ids
    other = Instructor.query.filter_by(display_name="Other").one()
    assert told() == {other.user_id}
    db.session.get(Batch, two["other_batch"]).instructor = None; db.session.commit()
    assert told() == {two["admin"]}                   # no trainer on the batch: only the admins can mark it


def test_closed_tower_does_not_say_open_now(app, client, data):
    from app.towers import save_open_towers
    save_open_towers([1]); db.session.commit()
    assert "ti-state-open" not in client.get("/tower/2/").get_data(as_text=True)
    save_open_towers([1, 2]); db.session.commit()
    assert "ti-state-open" in client.get("/tower/2/").get_data(as_text=True)
