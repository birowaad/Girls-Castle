"""Course weekly plan: the trainer's week template and one form per week, dates from the batch, the record button,
late work and recording clean-up."""
import io
from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import Program, Batch, Lesson, LessonProgress, Enrollment, Notification
from app.models.base import utcnow
from app.courses import week_plan as wp
from app.courses.recording import purge_old
from tests.conftest import login

SAT, SUN, MON, TUE, WED, THU, FRI = 5, 6, 0, 1, 2, 3, 4


def _audio(n_bytes=80000):
    return (io.BytesIO(b"\x1aE\xdf\xa3" + b"0" * n_bytes), "recording.webm", "audio/webm")


def _setup(app, data, tmp_path, start=None):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    b = db.session.get(Batch, data["batch"])
    b.start_date = start or date.today()
    b.end_date = b.start_date + timedelta(days=42)
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status="active"))
    from app.models import User
    db.session.get(User, data["member"]).preferred_language = "ar"
    db.session.commit()
    return db.session.get(Program, data["program"]), b


def _fill_week(client, p, week=1, **extra):
    form = {"action": "week", "week": week,
            f"presentation_{SAT}_title": "My dream job", f"presentation_{SAT}_text": "Talk for 3 minutes.",
            f"shadowing_{SUN}_url": "https://youtu.be/dQw4w9WgXcQ", f"shadowing_{TUE}_url": "https://youtu.be/dQw4w9WgXcQ",
            f"challenge_{SAT}_text": "What made you smile today?", f"challenge_{SUN}_text": "Your morning routine"}
    form.update(extra)
    return client.post(f"/admin/programs/{p.id}/weeks", data=form)


def test_ladder_and_dates():
    rows, bad = wp.parse_ladder("1-2:2, 3-4:3, 5-6:4, 7+:5")
    assert not bad and rows[-1] == (7, None, 5)
    plan = dict(wp.DEFAULT)
    assert [wp.ladder_minutes(plan, n) for n in (1, 2, 3, 6, 7, 12)] == [2, 2, 3, 4, 5, 5]
    assert wp.parse_ladder("1-2:2, nonsense")[1] == ["nonsense"]
    start = date(2026, 12, 23)                       # a Wednesday
    assert wp.week_saturday(start) == date(2026, 12, 19)
    assert wp.slot_day(start, 1, SAT) == start       # before the start date -> opens on the start date
    assert wp.slot_day(start, 2, SAT) == date(2026, 12, 26)
    assert wp.slot_day(start, 2, TUE) == date(2026, 12, 29)
    ls = Lesson(week_no=2, weekday=SAT, slot="presentation")
    opens, due = wp.lesson_dates(plan, start, ls)
    assert opens == datetime(2026, 12, 26, 5, 0)     # 08:00 Riyadh = 05:00 UTC
    assert due == datetime(2026, 12, 31, 6, 0)       # Thursday 08:00 in Sudan
    ch = Lesson(week_no=2, weekday=MON, slot="challenge")
    assert wp.lesson_dates(plan, start, ch)[1] == datetime(2026, 12, 29, 6, 0)       # the next morning
    sh = Lesson(week_no=2, weekday=SUN, slot="shadowing")
    assert wp.lesson_dates(plan, start, sh)[1] == datetime(2026, 12, 28, 6, 0)
    for first in (date(2026, 12, 23), date(2026, 12, 24)):      # week 1 cut short: the first Thursday after it opens
        due = wp.lesson_dates(plan, first, Lesson(week_no=1, weekday=SAT, slot="presentation"))[1]
        assert due == (datetime(2026, 12, 24, 6, 0) if first.day == 23 else datetime(2026, 12, 31, 6, 0))


def test_deadline_wording_by_zone():
    due = datetime(2026, 12, 27, 6, 0)
    assert wp.due_parts(due, "ar", 120) == (date(2026, 12, 27), "8:00 ص")
    assert wp.due_parts(due, "ar", 180)[1] == "8:00 ص بتوقيت السودان (9:00 ص بتوقيتك)"
    assert wp.due_parts(due, "en")[1] == "8:00 AM Sudan time (9:00 AM Makkah time)"
    assert wp.due_parts(due, "en", -480) == (date(2026, 12, 26), "10:00 PM your time")    # another date for her


def test_saving_the_plan_again_never_makes_an_open_task_late(app, data):
    p, b = _setup(app, data, "/tmp", start=date(2026, 12, 19))
    m = wp.week_module(p, 1)
    sh = Lesson(module_id=m.id, week_no=1, weekday=SUN, slot="shadowing", kind="video", title_ar="ش", title_en="S",
                publish_at=datetime(2026, 12, 20, 5), due_at=datetime(2026, 12, 25, 20, 59))     # the older deadline
    db.session.add(sh); db.session.commit()
    wp.apply_dates(p, b, now=datetime(2026, 12, 22, 12))
    assert sh.due_at == datetime(2026, 12, 25, 20, 59)
    wp.apply_dates(p, b, now=datetime(2026, 12, 20, 12))
    assert sh.due_at == datetime(2026, 12, 21, 6)


def test_migration_moves_only_deadlines_still_ahead(app, data):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).parents[1] / "migrations/versions/b5e8d1c3f7a6_task_deadlines_8am.py"
    spec = importlib.util.spec_from_file_location("deadlines", path)
    mig = importlib.util.module_from_spec(spec); spec.loader.exec_module(mig)
    p, b = _setup(app, data, "/tmp", start=date(2026, 12, 26))
    m = wp.week_module(p, 1)
    out, plan = {}, wp.load(p)
    for slot, day in (("presentation", SAT), ("shadowing", SAT), ("shadowing", SUN), ("challenge", SAT)):
        ls = Lesson(module_id=m.id, week_no=1, weekday=day, slot=slot, kind="task", title_ar="م", title_en="T",
                    due_at=datetime(2027, 1, 1, 20, 59))
        ls.publish_at = wp.lesson_dates(plan, b.start_date, ls)[0]
        db.session.add(ls)
        out[slot, day] = ls
    db.session.commit()
    mig.move(db.session.connection(), datetime(2026, 12, 27, 7))      # Saturday's new deadline has passed
    db.session.commit()
    db.session.expire_all()
    assert out["shadowing", SAT].due_at == out["challenge", SAT].due_at == datetime(2027, 1, 1, 20, 59)
    for key in (("presentation", SAT), ("shadowing", SUN)):           # the same as the app works out
        assert out[key].due_at == wp.lesson_dates(plan, b.start_date, out[key])[1]


def test_trainer_fills_a_week_then_picks_the_batch(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path, start=date.today() - timedelta(days=14))
    login(client, "trainer@t.dev"); client.get("/lang/ar")
    page = client.get(f"/admin/programs/{p.id}/weeks").get_data(as_text=True)
    assert "خطة الأسبوع" in page and "الملخص" in page and "الشادوينق" in page
    _fill_week(client, p)
    lessons = {(ls.slot, ls.weekday): ls for ls in Lesson.query.filter(Lesson.week_no == 1)}
    assert set(lessons) == {("presentation", SAT), ("shadowing", SUN), ("shadowing", TUE), ("challenge", SAT), ("challenge", SUN)}
    pres, ch = lessons[("presentation", SAT)], lessons[("challenge", SAT)]
    assert pres.kind == "task" and pres.review_mode == "teacher" and pres.record_seconds == 0
    assert ch.kind == "task" and ch.review_mode is None and ch.record_seconds == 120 and "2" in ch.title_ar
    assert lessons[("shadowing", SUN)].kind == "video" and lessons[("shadowing", SUN)].youtube_id()
    assert pres.is_held() and not pres.is_released()          # hidden until a batch is chosen
    assert pres.module.title_ar == "الأسبوع 1"
    client.post(f"/admin/programs/{p.id}/weeks", data={"action": "batch", "batch_id": b.id})
    db.session.expire_all()
    pres = db.session.get(Lesson, pres.id)
    assert pres.is_released() and pres.due_at and pres.due_at < utcnow()       # the batch began two weeks ago
    # the same week again with one box emptied: a task nobody sent is removed, the others stay
    _fill_week(client, p, **{f"challenge_{SUN}_text": ""})
    assert Lesson.query.filter_by(week_no=1, slot="challenge").count() == 1
    # week 3 uses the ladder: 3 minutes
    _fill_week(client, p, week=3)
    assert Lesson.query.filter_by(week_no=3, slot="challenge").first().record_seconds == 180


def test_template_change_and_bad_ladder(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path)
    login(client, "trainer@t.dev")
    r = client.post(f"/admin/programs/{p.id}/weeks", data={"action": "template", "pres_open": SUN, "pres_due": WED,
                                                         "shadow_days": [MON], "challenge_days": [SUN, MON],
                                                         "ladder": "1-3:3, 4+:6", "at": "07:30", "weeks": 8})
    assert r.status_code == 302
    plan = wp.load(db.session.get(Program, p.id))
    assert plan["pres_open"] == SUN and plan["shadow_days"] == [MON] and plan["weeks"] == 8 and plan["at"] == "07:30"
    client.post(f"/admin/programs/{p.id}/weeks", data={"action": "template", "ladder": "every week 2", "pres_open": SAT,
                                                     "pres_due": THU})
    assert wp.load(db.session.get(Program, p.id))["ladder"] == "1-3:3, 4+:6"      # refused, kept the old one


def test_other_trainer_cannot_open_the_plan(app, client, data):
    login(client, "trainer2@t.dev")
    assert client.get(f"/admin/programs/{data['program']}/weeks").status_code == 403


def _dated_week(client, p, b, due_in=timedelta(days=1)):
    """Fill week 1 for the batch; due_in moves every due date relative to now (negative = already past)."""
    login(client, "trainer@t.dev")
    client.post(f"/admin/programs/{p.id}/weeks", data={"action": "batch", "batch_id": b.id})
    _fill_week(client, p)
    client.post("/auth/logout")
    out = {(ls.slot, ls.weekday): ls for ls in Lesson.query.filter(Lesson.week_no == 1)}
    for ls in out.values():
        ls.publish_at, ls.due_at = utcnow() - timedelta(hours=1), utcnow() + due_in
    db.session.commit()
    from flask import g
    g.pop("lang", None)       # the test's app context keeps the trainer's page language otherwise
    return out


def test_daily_challenge_done_when_recording_is_long_enough(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    ls = _dated_week(client, p, b)[("challenge", SAT)]
    ls.due_at = (utcnow() + timedelta(days=1)).replace(hour=9)   # same day in Sudan and Makkah, at any hour the test runs
    db.session.commit()
    login(client, "member@t.dev")
    page = client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    assert "التسليم حتى " in page and "بتوقيت السودان (" in page and "بتوقيت مكة)" in page
    assert "data-recorder" in page and "سجّلي 2 دقائق على الأقل" in page and 'name="submission"' not in page
    # too short for the day's minutes: kept, not done yet
    r = client.post(f"/courses/lesson/{ls.id}/record", data={"seconds": 60, "audio": _audio()},
                    content_type="multipart/form-data")
    assert r.json["ok"] and not r.json["done"]
    prog = LessonProgress.query.filter_by(lesson_id=ls.id).one()
    first_key = prog.audio_key
    assert prog.status == "started" and (tmp_path / "course" / first_key).exists()
    r = client.post(f"/courses/lesson/{ls.id}/record", data={"seconds": 130, "audio": _audio()},
                    content_type="multipart/form-data")
    assert r.json["done"] and r.json["done_url"].endswith(f"lesson={ls.id}")
    prog = LessonProgress.query.filter_by(lesson_id=ls.id).one()
    assert prog.status == "completed" and prog.audio_seconds == 130 and not prog.is_late
    assert not (tmp_path / "course" / first_key).exists()          # the older recording was replaced
    assert client.get(f"/courses/recording/{prog.id}").status_code == 200
    # a text answer cannot complete a recording task
    client.post(f"/courses/lesson/{ls.id}/submit", data={"submission": "hello there"})
    assert LessonProgress.query.filter_by(lesson_id=ls.id).one().submission is None


def test_recording_checks(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    ls = _dated_week(client, p, b)[("challenge", SAT)]
    login(client, "member@t.dev")
    r = client.post(f"/courses/lesson/{ls.id}/record", data={"seconds": 2, "audio": _audio()}, content_type="multipart/form-data")
    assert r.status_code == 400
    r = client.post(f"/courses/lesson/{ls.id}/record", data={"seconds": 600, "audio": _audio(100)},
                    content_type="multipart/form-data")                  # far too small for ten minutes
    assert r.status_code == 400
    r = client.post(f"/courses/lesson/{ls.id}/record",
                    data={"seconds": 60, "audio": (io.BytesIO(b"x" * 50000), "notes.exe", "application/octet-stream")},
                    content_type="multipart/form-data")
    assert r.status_code == 400


def test_presentation_goes_to_the_trainer_who_hears_it(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    pres = _dated_week(client, p, b)[("presentation", SAT)]
    login(client, "member@t.dev")
    r = client.post(f"/courses/lesson/{pres.id}/record", data={"seconds": 95, "audio": _audio()},
                    content_type="multipart/form-data")
    assert r.json["done"]
    prog = LessonProgress.query.filter_by(lesson_id=pres.id).one()
    assert prog.awaiting_grade
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.task_to_grade").count() == 1
    client.post("/auth/logout")
    login(client, "member2@t.dev")
    assert client.get(f"/courses/recording/{prog.id}").status_code == 404      # another student cannot play it
    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    html = client.get(f"/admin/programs/{p.id}/grading").get_data(as_text=True)
    assert f"/courses/recording/{prog.id}" in html and "1:35" in html
    assert client.get(f"/courses/recording/{prog.id}").status_code == 200
    client.post("/auth/logout")
    login(client, "trainer2@t.dev")
    assert client.get(f"/courses/recording/{prog.id}").status_code == 404     # not her course


def test_late_work_is_marked_and_earns_fewer_points_then_closes(app, client, data, tmp_path):
    from app.journey import contribution, points
    p, b = _setup(app, data, tmp_path, start=date.today() - timedelta(days=10))
    ls = _dated_week(client, p, b, due_in=-timedelta(days=2))[("challenge", SAT)]
    assert ls.is_late() and not ls.is_closed()
    login(client, "member@t.dev")
    assert "يمكنكِ الإرسال متأخرة" in client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    from app.models import User
    user = db.session.get(User, data["member"])
    before = points(contribution(user))
    r = client.post(f"/courses/lesson/{ls.id}/record", data={"seconds": 125, "audio": _audio()},
                    content_type="multipart/form-data")
    assert r.json["done"]
    assert LessonProgress.query.filter_by(lesson_id=ls.id).one().is_late
    assert points(contribution(user)) - before == 1                    # the late value (1) instead of 3
    assert "سُلّمت متأخرة" in client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    # a week after the due date it closes
    other = Lesson.query.filter_by(week_no=1, slot="challenge", weekday=SUN).one()
    other.due_at = utcnow() - timedelta(days=8)
    db.session.commit()
    r = client.post(f"/courses/lesson/{other.id}/record", data={"seconds": 125, "audio": _audio()},
                    content_type="multipart/form-data")
    assert r.status_code == 400


def test_recordings_are_removed_30_days_after_the_batch(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    ls = _dated_week(client, p, b)[("challenge", SAT)]
    login(client, "member@t.dev")
    client.post(f"/courses/lesson/{ls.id}/record", data={"seconds": 125, "audio": _audio()}, content_type="multipart/form-data")
    prog = LessonProgress.query.filter_by(lesson_id=ls.id).one()
    key = prog.audio_key
    assert purge_old() == 0
    assert purge_old(today=b.end_date + timedelta(days=31)) == 1
    prog = db.session.get(LessonProgress, prog.id)
    assert prog.audio_key is None and prog.audio_seconds == 125 and prog.status == "completed"
    assert not (tmp_path / "course" / key).exists()


def test_old_auto_schedule_leaves_planned_lessons_alone(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    ls = _dated_week(client, p, b)[("presentation", SAT)]
    when = ls.publish_at
    login(client, "trainer@t.dev")
    client.post(f"/admin/programs/{p.id}/content", data={"action": "autoschedule", "step": "apply", "scope": "all",
                                                         "start": (date.today() + timedelta(days=40)).isoformat(),
                                                         "at": "08:00", "days": ["sat"]})
    assert db.session.get(Lesson, ls.id).publish_at == when


def test_links_pictures_and_files_on_any_task(app, client, data, tmp_path):
    from app.models import LessonFile
    p, b = _setup(app, data, tmp_path)
    login(client, "trainer@t.dev")
    page = client.get(f"/admin/programs/{p.id}/weeks?week=1").get_data(as_text=True)
    assert 'data-prepare="wpPrepare"' in page and f'name="challenge_{SAT}_url"' in page and f'name="partner_{SAT}_url"' in page
    # adding a file to an empty task: the page saves the week first (JSON) and gets the task to attach to
    r = client.post(f"/admin/programs/{p.id}/weeks", data={"action": "week", "week": 1, f"challenge_{MON}_keep": "1",
                                                         f"challenge_{SAT}_url": "https://example.org/words.pdf"},
                    headers={"Accept": "application/json"})
    assert r.json["ok"]
    ch_id = r.json["ids"][f"challenge_{MON}"]
    assert db.session.get(Lesson, ch_id).slot == "challenge"
    assert Lesson.query.filter_by(week_no=1, slot="challenge", weekday=SAT).one().video_url == "https://example.org/words.pdf"
    lf = LessonFile(lesson_id=ch_id, kind="image", status="ready", storage="local", key="a" * 32 + ".jpg", original_name="map.jpg")
    db.session.add(lf)
    db.session.commit()
    # saving again with the boxes empty keeps a task that has a file
    client.post(f"/admin/programs/{p.id}/weeks", data={"action": "week", "week": 1})
    assert db.session.get(Lesson, ch_id) is not None
    page = client.get(f"/admin/programs/{p.id}/weeks?week=1").get_data(as_text=True)
    assert "map.jpg" in page and f'id="del-{lf.id}"' in page
    back = f"/admin/programs/{p.id}/weeks?week=1#task-challenge_{MON}"
    r = client.post(f"/admin/lesson-files/{lf.id}/delete", data={"back": back})
    assert r.headers["Location"].endswith(back) and db.session.get(LessonFile, lf.id) is None
    r = client.post(f"/admin/lesson-files/999/delete", data={"back": "https://evil.example/"})
    assert r.status_code == 404


def _send(client, ls, seconds=130):
    return client.post(f"/courses/lesson/{ls.id}/record", data={"seconds": seconds, "audio": _audio()},
                       content_type="multipart/form-data")


def test_member_deletes_her_recording_and_sends_a_new_one(app, client, data, tmp_path):
    from app.journey import contribution, points
    from app.models import User, ProgressRecord
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    ls = _dated_week(client, p, b)[("challenge", SAT)]
    login(client, "member@t.dev")
    user = db.session.get(User, data["member"])
    url = f"/courses/lesson/{ls.id}/record/delete"
    assert url not in client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)       # nothing sent yet
    client.post(url)                                                                     # and nothing breaks
    before = points(contribution(user))
    _send(client, ls)
    earned = points(contribution(user))
    prog = LessonProgress.query.filter_by(lesson_id=ls.id).one()
    pid, key = prog.id, prog.audio_key
    page = client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    assert url in page and "احذفي التسجيل" in page and "انتهى موعد التسليم" not in page
    client.get("/lang/en")
    from flask import g
    g.pop("lang", None)       # the test's app context keeps the first page language otherwise
    assert "Delete recording" in client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)
    # another student's request does not touch it
    client.post("/auth/logout")
    login(client, "member2@t.dev")
    assert client.post(url).status_code == 403
    client.post("/auth/logout")
    login(client, "member@t.dev")
    assert client.post(url).status_code == 302
    prog = db.session.get(LessonProgress, pid)
    assert (prog.status, prog.audio_key, prog.audio_seconds, prog.completed_at) == ("started", None, None, None)
    assert not (tmp_path / "course" / key).exists()
    assert points(contribution(user)) == before                    # the points wait for the new recording
    assert client.get(f"/courses/recording/{pid}").status_code == 404
    assert _send(client, ls).json["done"]
    assert db.session.get(LessonProgress, pid).status == "completed"
    assert points(contribution(user)) == earned > before           # the same points again, not more
    assert ProgressRecord.query.filter_by(user_id=user.id, kind="activity").count() == 1


def test_marked_or_closed_recordings_cannot_be_deleted(app, client, data, tmp_path):
    p, b = _setup(app, data, tmp_path, start=wp.week_saturday(date.today()))
    week = _dated_week(client, p, b)
    pres, ch = week[("presentation", SAT)], week[("challenge", SAT)]
    grading = f"/admin/programs/{p.id}/grading"
    login(client, "member@t.dev")
    _send(client, pres)
    prog = LessonProgress.query.filter_by(lesson_id=pres.id).one()
    client.post(f"/courses/lesson/{pres.id}/record/delete")
    # the trainer had the page open: her mark is refused because there is no recording behind it
    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    client.post(grading, data={"progress_id": prog.id, "score": 80})
    assert db.session.get(LessonProgress, prog.id).teacher_score is None
    assert f"/courses/recording/{prog.id}" not in client.get(grading).get_data(as_text=True)
    client.post("/auth/logout")
    login(client, "member@t.dev")
    assert _send(client, pres, 95).json["done"]
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.task_to_grade").count() == 2
    client.post("/auth/logout")
    login(client, "trainer@t.dev")
    client.post(grading, data={"progress_id": prog.id, "score": 90})
    client.post("/auth/logout")
    login(client, "member@t.dev")
    key = db.session.get(LessonProgress, prog.id).audio_key
    page = client.get(f"/courses/lesson/{pres.id}").get_data(as_text=True)
    assert "record/delete" not in page and "rec-start" not in page and f"/courses/recording/{prog.id}" in page
    client.post(f"/courses/lesson/{pres.id}/record/delete")
    assert _send(client, pres).status_code == 400
    kept = db.session.get(LessonProgress, prog.id)
    assert kept.audio_key == key and kept.teacher_score == 90 and (tmp_path / "course" / key).exists()
    # late but open: she is warned first; closed: it stays
    _send(client, ch)
    ch.due_at = utcnow() - timedelta(days=2)
    db.session.commit()
    page = client.get(f"/courses/lesson/{ch.id}").get_data(as_text=True)
    assert "record/delete" in page and "rec-start" in page
    assert ("انتهى موعد التسليم" in page) or ("the due date has passed" in page)
    ch.due_at = utcnow() - timedelta(days=8)
    db.session.commit()
    assert "record/delete" not in client.get(f"/courses/lesson/{ch.id}").get_data(as_text=True)
    client.post(f"/courses/lesson/{ch.id}/record/delete")
    assert LessonProgress.query.filter_by(lesson_id=ch.id).one().audio_key
