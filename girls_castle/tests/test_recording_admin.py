"""The team deletes a member's recordings (app/admin/recording_routes.py) and plays them faster (partials/_player.html)."""
from datetime import date

from app.courses import week_plan as wp
from app.extensions import db
from app.models import LessonProgress, Notification, PlacementAttempt, PlacementAudio, ProgressRecord
from .conftest import login
from .test_week_plan import SAT, _dated_week, _send, _setup


def _as(client, who):
    client.post("/auth/logout")
    login(client, f"{who}@t.dev")


def _sent(app, client, data, tmp_path, slot="presentation"):
    """The student sent one recording; returns (program, its progress row)."""
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    ls = _dated_week(client, p, b)[(slot, SAT)]
    login(client, "member@t.dev")
    assert _send(client, ls).json["done"]
    return p, LessonProgress.query.filter_by(lesson_id=ls.id).one()


def _delete(client, prog, **form):
    form.setdefault("seen", f"{prog.audio_key}:{prog.teacher_score}")
    return client.post(f"/admin/recordings/{prog.id}/delete", data=form)


def test_trainer_deletes_an_unmarked_recording_with_a_reason(app, client, data, tmp_path):
    p, prog = _sent(app, client, data, tmp_path)
    pid, key, link = prog.id, prog.audio_key, f"/admin/recordings/{prog.id}/delete"
    assert client.get(link).status_code == 403                       # members never
    _as(client, "trainer2")
    assert client.get(link).status_code == 403                       # not her course
    _as(client, "trainer")
    for page in (f"/admin/programs/{p.id}/grading", f"/admin/programs/{p.id}/done", f"/admin/members/{data['member']}"):
        html = client.get(page).get_data(as_text=True)
        assert link in html and 'data-rate="1.75"' in html and html.count("js/player.js") == 1, page
    page = client.get(link).get_data(as_text=True)
    assert 'value="keep"' not in page                                # it still waits for her mark
    assert _delete(client, prog, mode="keep").status_code == 400
    assert _delete(client, prog, mode="redo", seen="older:None").status_code == 302
    assert db.session.get(LessonProgress, pid).audio_key == key      # she sent another one meanwhile: asked again
    r = _delete(client, prog, mode="redo", reason=" صوت | غير\nواضح ", next="//evil.example")
    assert r.headers["Location"].endswith(f"/admin/members/{data['member']}")
    prog = db.session.get(LessonProgress, pid)
    assert (prog.status, prog.audio_key, prog.completed_at) == ("started", None, None)
    assert not (tmp_path / "course" / key).exists()
    assert ProgressRecord.query.filter_by(user_id=data["member"], kind="activity").count() == 0
    n = Notification.query.filter_by(user_id=data["member"], message_key="notif.rec_redo_why").one()
    assert n.param_dict()["reason"] == "صوت / غير واضح"
    assert link not in client.get(f"/admin/programs/{p.id}/grading").get_data(as_text=True)
    _as(client, "member")
    assert "صوت / غير واضح" in client.get("/my-castle/").get_data(as_text=True)
    assert _send(client, prog.lesson).json["done"]                   # and she can send again


def test_marked_recording_is_deleted_by_admins_only(app, client, data, tmp_path):
    p, prog = _sent(app, client, data, tmp_path)
    pid, key = prog.id, prog.audio_key
    _as(client, "trainer")
    client.post(f"/admin/programs/{p.id}/grading", data={"progress_id": pid, "score": 90, "feedback": "Good"})
    assert f"/admin/recordings/{pid}/delete" not in client.get(f"/admin/programs/{p.id}/grading").get_data(as_text=True)
    prog = db.session.get(LessonProgress, pid)
    _delete(client, prog, mode="redo")
    assert db.session.get(LessonProgress, pid).audio_key == key
    _as(client, "admin")
    # only the voice: the task, its mark and its length stay
    _delete(client, prog, mode="keep")
    prog = db.session.get(LessonProgress, pid)
    assert (prog.status, prog.audio_key, prog.audio_seconds, prog.teacher_score) == ("completed", None, 130, 90)
    assert not (tmp_path / "course" / key).exists()
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.rec_keep").count() == 1


def test_admin_reopens_a_marked_task(app, client, data, tmp_path):
    p, prog = _sent(app, client, data, tmp_path)
    pid = prog.id
    _as(client, "admin")
    client.post(f"/admin/programs/{p.id}/grading", data={"progress_id": pid, "score": 40, "feedback": "Again"})
    _delete(client, db.session.get(LessonProgress, pid), mode="redo")
    prog = db.session.get(LessonProgress, pid)
    assert (prog.status, prog.audio_key, prog.teacher_score, prog.teacher_feedback, prog.graded_at) == ("started", None, None, None, None)
    _as(client, "member")
    assert _send(client, prog.lesson).json["done"]
    assert db.session.get(LessonProgress, pid).awaiting_grade


def test_placement_answer_is_deleted_and_the_result_stays(app, client, data):
    a = PlacementAttempt(user_id=data["member"], quiz_score=70, total=70, suggested_level="B1-B2", details="{}",
                         audio_files="db:0,db:1")
    db.session.add(a)
    db.session.flush()
    db.session.add_all([PlacementAudio(attempt_id=a.id, n=n, mime="audio/webm", data=b"x") for n in (0, 1)])
    db.session.commit()
    url = f"/admin/placements/{a.id}/recordings/0/delete"
    login(client, "trainer@t.dev")
    assert client.get(url).status_code == 403
    _as(client, "admin")
    assert url in client.get(f"/admin/members/{data['member']}").get_data(as_text=True)
    assert client.get(url).status_code == 200
    client.post(url, data={"next": "/admin/placements"})
    a = db.session.get(PlacementAttempt, a.id)
    assert a.audio_list() == ["", "db:1"] and a.quiz_score == 70
    assert [r.n for r in PlacementAudio.query.filter_by(attempt_id=a.id)] == [1]
    assert client.get(f"/placement/audio/{a.id}/0").status_code == 404
    assert client.get(f"/placement/audio/{a.id}/1").status_code == 200
    title = client.get("/admin/placements").get_data(as_text=True).split("<title>")[1].split("</title>")[0]
    assert "script" not in title
