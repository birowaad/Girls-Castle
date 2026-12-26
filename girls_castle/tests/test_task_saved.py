"""What a student finishes must be counted: pages left open for long, two requests at once, short recordings, students
added after the day's pairs were made, and the team's view of why a task is not counted yet."""
import io
import re
from datetime import timedelta

from flask import g

from app import create_app
from app.extensions import db
from app.models import CourseModule, Enrollment, Lesson, LessonProgress, PartnerPair, PracticeRoom, Program, VoiceSession
from app.models.base import utcnow
from app.courses.partners import pair_room, pairs_for
from app.courses.tasks import progress_row
from config import TestConfig
from tests.conftest import login, make
from tests.test_partners import SAT, _plan, _setup


def _lessons(data):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1")
    now = utcnow()
    video = Lesson(module=m, kind="video", title_en="Shadow", title_ar="شادوينق", publish_at=now - timedelta(minutes=5))
    talk = Lesson(module=m, kind="task", title_en="Challenge", title_ar="تحدي", record_seconds=120,
                  publish_at=now - timedelta(minutes=5), due_at=now + timedelta(days=1))
    db.session.add_all([m, video, talk, Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")])
    db.session.commit()
    return p, video, talk


def _status(lesson, user_id):
    db.session.expire_all()
    r = LessonProgress.query.filter_by(lesson_id=lesson.id, user_id=user_id).first()
    return r.status if r else None


def _record(client, lesson, seconds):
    return client.post(f"/courses/lesson/{lesson.id}/record", content_type="multipart/form-data", data={
        "seconds": seconds, "audio": (io.BytesIO(b"x" * seconds * 500), "a.webm", "audio/webm")}).get_json()


def test_form_token_lasts_as_long_as_the_sign_in():
    assert create_app(TestConfig).config["WTF_CSRF_TIME_LIMIT"] is None


def test_an_old_page_gets_a_fresh_token_and_the_work_is_saved(app, client, data):
    _p, video, _talk = _lessons(data)
    login(client, "member@t.dev")
    app.config["WTF_CSRF_ENABLED"] = True
    url = f"/courses/lesson/{video.id}/progress"
    r = client.post(url, json={"status": "completed"}, headers={"X-CSRFToken": "old"})
    assert r.status_code == 400 and r.get_json()["csrf"]
    g.pop("csrf_token", None)
    r = client.post(url, json={"status": "completed"}, headers={"X-CSRFToken": r.get_json()["csrf"]})
    assert r.get_json()["status"] == "completed" and _status(video, data["member"]) == "completed"
    # a plain form goes back to its page (never to another site)
    r = client.post(url, data={"status": "completed"}, headers={"Referer": f"http://localhost/courses/lesson/{video.id}"})
    assert r.status_code == 302 and r.headers["Location"] == f"/courses/lesson/{video.id}"
    r = client.post(url, data={"status": "completed"}, headers={"Referer": "https://evil.test/x"})
    assert r.status_code == 400 and "Location" not in r.headers


def test_a_second_request_finds_the_row_the_first_one_made(app, client, data, monkeypatch):
    """"started" and "completed" arrive together: the row appears between the look-up and the insert."""
    from flask_sqlalchemy.query import Query
    _p, video, _talk = _lessons(data)
    uid, lid = data["member"], video.id
    db.session.add(LessonProgress(user_id=uid, lesson_id=lid, status="started", watched_seconds=7))
    db.session.commit()
    real, calls = Query.first, []

    def first(self):
        calls.append(1)
        return None if len(calls) == 1 else real(self)
    monkeypatch.setattr(Query, "first", first)
    assert progress_row(uid, lid).watched_seconds == 7
    monkeypatch.undo()
    assert LessonProgress.query.filter_by(user_id=uid, lesson_id=lid).count() == 1


def test_short_recording_says_it_does_not_count_yet(app, client, data):
    _p, _video, talk = _lessons(data)
    login(client, "member@t.dev")
    out = _record(client, talk, 100)
    assert out["done"] is False and "1:40" in out["message"] and "2:00" in out["message"]
    page = client.get(f"/courses/lesson/{talk.id}").get_data(as_text=True)
    assert 'class="rec-short"' in page and "1:40" in page           # it stays on the page, not only a passing message
    assert _record(client, talk, 121)["done"] is True
    assert 'class="rec-short"' not in client.get(f"/courses/lesson/{talk.id}").get_data(as_text=True)


def test_pages_with_her_tasks_are_never_shown_from_an_old_copy(app, client, data):
    _lessons(data)
    login(client, "member@t.dev")
    for url in ("/courses/speaking-course", "/my-castle/", "/my-castle/done"):
        r = client.get(url)
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store", url


def test_student_added_after_the_pairs_were_made_gets_a_partner(app, client, data):
    p, b, m3 = _setup(app, data)
    calls, _live = _plan(client, p, b)
    sat = calls[SAT]
    pairs_for(sat, b)
    room = pair_room(PartnerPair.query.one(), data["member"])
    ids = []
    for n in (4, 5, 6):
        u = make(f"member{n}@t.dev", "member", f"New {n}")
        db.session.flush()
        db.session.add(Enrollment(user_id=u.id, batch_id=b.id, status="active"))
        ids.append(u.id)
    db.session.commit()
    pairs = pairs_for(sat, b)
    everyone = sorted(i for x in pairs for i in x.ids())
    assert everyone == sorted([data["member"], data["member2"], m3, *ids])          # each one once
    assert sorted(len(x.ids()) for x in pairs) == [3, 3]
    assert [x.id for x in pairs_for(sat, b)] == [x.id for x in pairs]               # and then they stay
    assert room.capacity == 3
    sat.due_at = utcnow() - timedelta(days=30)                                       # a closed day is left as it was
    late = make("member7@t.dev", "member", "New 7")
    db.session.flush()
    db.session.add(Enrollment(user_id=late.id, batch_id=b.id, status="active"))
    db.session.commit()
    assert late.id not in [i for x in pairs_for(sat, b) for i in x.ids()]


def test_team_sees_why_a_task_is_not_counted(app, client, data):
    p, b, _m3 = _setup(app, data)
    calls, _live = _plan(client, p, b)
    module = calls[SAT].module
    talk = Lesson(module=module, kind="task", title_en="Two minutes", title_ar="دقيقتان", record_seconds=120)
    video = Lesson(module=module, kind="video", title_en="Clip", title_ar="مقطع")
    db.session.add_all([talk, video])
    pair = pairs_for(calls[SAT], b)[0]
    room = pair_room(pair, data["member"])
    db.session.add(VoiceSession(user_id=data["member"], room_id=room.id, sid="x", seconds=250))
    db.session.commit()
    login(client, "member@t.dev")
    _record(client, talk, 80)
    client.post(f"/courses/lesson/{video.id}/progress", json={"status": "started"})
    client.post("/auth/logout")
    g.pop("lang", None)
    login(client, "trainer@t.dev")
    html = client.get(f"/admin/programs/{p.id}/done?member={data['member']}").get_data(as_text=True)
    rows = dict(re.findall(r'<li class="row"><span dir="auto">([^<]*)</span><small class="muted">([^<]*)</small>', html))
    assert "1:20" in rows["Two minutes"] and "2:00" in rows["Two minutes"]
    assert rows["Clip"] == "Started, not finished"
    assert any("4:10" in v and "10:00" in v for v in rows.values())
    assert "Nothing arrived" in rows.values()
