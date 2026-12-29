"""Weekly plan, phase 2: partner pairs (one partner for the whole week, private room, done by talk time, trainer swap)
and live sessions (external link or the batch's platform room, attendance by itself)."""
from datetime import date, timedelta
from itertools import combinations

from flask import g

from app.extensions import db
from app.models import (Program, Batch, Lesson, LessonProgress, Enrollment, PartnerPair, PracticeRoom, VoiceSession,
                        Attendance, Session)
from app.models.base import utcnow
from app.courses import week_plan as wp
from app.courses.partners import round_robin, sync_attendance, sweep
from tests.conftest import login, make

SAT, SUN, WED = 5, 6, 2


def test_round_robin_new_partner_every_turn():
    ids = [1, 2, 3, 4, 5, 6]
    seen = set()
    for turn in range(5):
        pairs = round_robin(ids, turn)
        assert sorted(x for p in pairs for x in p) == ids
        for p in pairs:
            key = tuple(sorted(p))
            assert key not in seen          # nobody meets the same partner twice in five days
            seen.add(key)
    assert seen == set(combinations(ids, 2))
    odd = round_robin([1, 2, 3, 4, 5], 0)
    assert sorted(len(p) for p in odd) == [2, 3] and sorted(x for p in odd for x in p) == [1, 2, 3, 4, 5]
    assert round_robin([7], 0) == [[7]]


def _setup(app, data):
    p = db.session.get(Program, data["program"])
    b = db.session.get(Batch, data["batch"])
    b.start_date = wp.week_saturday(date.today())
    b.end_date = b.start_date + timedelta(days=42)
    m3 = make("member3@t.dev", "member", "Huda Member")
    db.session.flush()
    for uid in (data["member"], data["member2"], m3.id):
        db.session.add(Enrollment(user_id=uid, batch_id=b.id, status="active"))
    db.session.commit()
    return p, b, m3.id


def _plan(client, p, b, live_url=""):
    login(client, "trainer@t.dev")
    client.post(f"/admin/programs/{p.id}/weeks", data={"action": "batch", "batch_id": b.id})
    client.post(f"/admin/programs/{p.id}/weeks", data={
        "action": "week", "week": 1,
        f"partner_{SAT}_text": "Talk about your favourite food", f"partner_{SUN}_text": "Your plans for the weekend",
        f"live_{WED}_title": "Past tense", f"live_{WED}_text": "Stories in the past", f"live_{WED}_url": live_url})
    client.post("/auth/logout")
    g.pop("lang", None)
    calls = {ls.weekday: ls for ls in Lesson.query.filter_by(week_no=1, slot="partner")}
    for ls in calls.values():                  # open now, due tomorrow
        ls.publish_at, ls.due_at = utcnow() - timedelta(hours=1), utcnow() + timedelta(days=1)
    db.session.commit()
    return calls, Lesson.query.filter_by(week_no=1, slot="live").one()


def test_partner_call_pairs_private_room_and_done_by_talk_time(app, client, data):
    p, b, m3 = _setup(app, data)
    calls, _live = _plan(client, p, b)
    sat = calls[SAT]
    assert sat.kind == "task" and sat.record_seconds is None
    login(client, "member@t.dev")
    html = client.get(f"/courses/lesson/{sat.id}").get_data(as_text=True)
    assert "partner-room" in html and 'name="submission"' not in html
    pairs = PartnerPair.query.filter_by(lesson_id=sat.id).all()
    assert len(pairs) == 1 and sorted(pairs[0].ids()) == sorted([data["member"], data["member2"], m3])  # 3 = one trio
    r = client.get(f"/courses/lesson/{sat.id}/partner-room")
    room = db.session.get(PracticeRoom, PartnerPair.query.filter_by(lesson_id=sat.id).one().room_id)
    assert r.headers["Location"].endswith(f"/practice/room/{room.id}") and room.kind == "pair"
    assert f"/practice/room/{room.id}" not in client.get("/practice/").get_data(as_text=True)   # not in the public list
    # ten minutes of talking -> done by itself
    db.session.add(VoiceSession(user_id=data["member"], room_id=room.id, sid="x", seconds=11 * 60))
    db.session.commit()
    r = client.get(f"/courses/lesson/{sat.id}")
    assert r.headers["Location"].endswith(f"/courses/well-done?lesson={sat.id}")
    assert LessonProgress.query.filter_by(lesson_id=sat.id, user_id=data["member"]).one().status == "completed"
    assert LessonProgress.query.filter_by(lesson_id=sat.id, user_id=data["member2"]).first() is None
    client.post(f"/courses/lesson/{sat.id}/progress", data={"status": "completed"})   # no self-marking
    assert LessonProgress.query.filter_by(lesson_id=sat.id, user_id=data["member2"]).first() is None


def test_done_button_when_she_called_someone_else(app, client, data):
    p, b, m3 = _setup(app, data)
    calls, live = _plan(client, p, b)
    sat = calls[SAT]
    login(client, "member@t.dev")
    assert "partner-done" in client.get(f"/courses/lesson/{sat.id}").get_data(as_text=True)
    r = client.post(f"/courses/lesson/{sat.id}/partner-done")
    assert r.headers["Location"].endswith(f"/courses/well-done?lesson={sat.id}")
    row = LessonProgress.query.filter_by(lesson_id=sat.id, user_id=data["member"]).one()
    assert row.status == "completed" and row.completed_at and not row.is_late
    html = client.get(f"/courses/lesson/{sat.id}").get_data(as_text=True)
    assert "partner-done" not in html and "partner-room" in html      # her assigned partner may still want the call
    assert sat.title_en in client.get("/my-castle/done").get_data(as_text=True)
    # pressing twice, or talking in the pair's room later, changes nothing
    first = row.completed_at
    client.post(f"/courses/lesson/{sat.id}/partner-done")
    client.get(f"/courses/lesson/{sat.id}/partner-room")
    room_id = PartnerPair.query.filter_by(lesson_id=sat.id).one().room_id
    for uid in (data["member"], data["member2"]):
        db.session.add(VoiceSession(user_id=uid, room_id=room_id, sid=f"v{uid}", seconds=11 * 60))
    db.session.commit()
    sweep()
    assert LessonProgress.query.filter_by(lesson_id=sat.id, user_id=data["member"]).one().completed_at == first
    assert LessonProgress.query.filter_by(lesson_id=sat.id, user_id=data["member2"]).one().status == "completed"
    # only for partner calls, and not after the task has closed
    live.publish_at = utcnow() - timedelta(hours=1)
    sun = calls[SUN]
    sun.publish_at, sun.due_at = utcnow() - timedelta(days=30), utcnow() - timedelta(days=29)
    db.session.commit()
    assert client.post(f"/courses/lesson/{live.id}/partner-done").status_code == 404
    client.post(f"/courses/lesson/{sun.id}/partner-done")
    assert LessonProgress.query.filter_by(lesson_id=sun.id, user_id=data["member"]).first() is None


def test_trainer_sees_who_pressed_done(app, client, data):
    p, b, m3 = _setup(app, data)
    calls, _live = _plan(client, p, b)
    login(client, "member@t.dev")
    client.post(f"/courses/lesson/{calls[SAT].id}/partner-done")
    client.post("/auth/logout")
    g.pop("lang", None)
    login(client, "trainer@t.dev")
    html = client.get(f"/admin/programs/{p.id}/partners?lesson={calls[SAT].id}").get_data(as_text=True)
    assert html.count('class="chip chip-gold">✓') == 1


def test_pair_room_is_only_for_the_pair(app, client, data):
    p, b, m3 = _setup(app, data)
    calls, _live = _plan(client, p, b)
    sat = calls[SAT]
    # two pairs of two: add a fourth student
    m4 = make("member4@t.dev", "member", "Reem Member")
    db.session.flush()
    db.session.add(Enrollment(user_id=m4.id, batch_id=b.id, status="active"))
    db.session.commit()
    login(client, "member@t.dev")
    client.get(f"/courses/lesson/{sat.id}/partner-room")
    mine = next(x for x in PartnerPair.query.filter_by(lesson_id=sat.id) if data["member"] in x.ids())
    other = next(x for x in PartnerPair.query.filter_by(lesson_id=sat.id) if data["member"] not in x.ids())
    client.post("/auth/logout")
    outsider = db.session.get(type(m4), other.ids()[0])
    login(client, outsider.email)
    r = client.get(f"/practice/room/{mine.room_id}")
    assert r.status_code == 302 and f"/practice/room/{mine.room_id}" not in r.headers["Location"]
    assert client.post(f"/practice/room/{mine.room_id}/voice/join").status_code == 403


def test_partner_stays_all_week_and_trainer_swaps(app, client, data):
    p, b, m3 = _setup(app, data)
    m4 = make("member4@t.dev", "member", "Reem Member")
    db.session.flush()
    db.session.add(Enrollment(user_id=m4.id, batch_id=b.id, status="active"))
    db.session.commit()
    calls, _live = _plan(client, p, b)
    login(client, "trainer@t.dev")
    page = client.get(f"/admin/programs/{p.id}/partners?lesson={calls[SAT].id}").get_data(as_text=True)
    assert "Huda Member" in page and "Reem Member" in page
    assert client.get(f"/admin/programs/{p.id}/partners?lesson={calls[SUN].id}").status_code == 200
    sat = {tuple(sorted(x.ids())) for x in PartnerPair.query.filter_by(lesson_id=calls[SAT].id)}
    sun = {tuple(sorted(x.ids())) for x in PartnerPair.query.filter_by(lesson_id=calls[SUN].id)}
    assert len(sat) == 2 and sat == sun          # everyone keeps her partner
    a, c = sorted(sat)[0][0], sorted(sat)[1][0]
    client.post(f"/admin/programs/{p.id}/partners", data={"lesson": calls[SAT].id, "a": a, "b": c})
    after = {tuple(sorted(x.ids())) for x in PartnerPair.query.filter_by(lesson_id=calls[SAT].id)}
    assert after != sat and sorted(x for pr in after for x in pr) == sorted(x for pr in sat for x in pr)


def test_live_session_in_the_platform_room_counts_attendance(app, client, data):
    p, b, m3 = _setup(app, data)
    _calls, live = _plan(client, p, b)
    sess = live.live_session
    assert sess and sess.batch_id == b.id and sess.meeting_url.endswith(f"/courses/live/{live.id}")
    assert sess.starts_at.hour == 17                     # 20:00 Makkah
    live.publish_at = utcnow() - timedelta(hours=2)
    sess.starts_at = utcnow() + timedelta(hours=3)
    db.session.commit()
    login(client, "member@t.dev")
    r = client.get(f"/courses/live/{live.id}")
    assert r.headers["Location"].endswith(f"/courses/lesson/{live.id}")          # not open yet
    sess.starts_at = utcnow() - timedelta(minutes=5)
    db.session.commit()
    r = client.get(f"/courses/live/{live.id}")
    room = PracticeRoom.query.filter_by(kind="live", batch_id=b.id).one()
    assert r.headers["Location"].endswith(f"/practice/room/{room.id}")
    db.session.add(VoiceSession(user_id=data["member"], room_id=room.id, sid="y", seconds=20 * 60))
    db.session.add(VoiceSession(user_id=data["member2"], room_id=room.id, sid="z", seconds=60))
    db.session.commit()
    sync_attendance(live)
    db.session.commit()
    att = {a.user_id: a.status for a in Attendance.query.filter_by(session_id=sess.id)}
    assert att == {data["member"]: "present"}
    assert LessonProgress.query.filter_by(lesson_id=live.id, user_id=data["member"]).one().status == "completed"
    assert "mark_done" not in client.get(f"/courses/lesson/{live.id}").get_data(as_text=True)


def test_live_session_with_external_link_and_trainer_marks(app, client, data):
    p, b, m3 = _setup(app, data)
    _calls, live = _plan(client, p, b, live_url="https://zoom.us/j/123")
    live.publish_at = utcnow() - timedelta(hours=2)
    live.live_session.starts_at = utcnow() - timedelta(hours=1)
    db.session.commit()
    login(client, "member@t.dev")
    assert client.get(f"/courses/live/{live.id}").headers["Location"] == "https://zoom.us/j/123"
    db.session.add(Attendance(session_id=live.session_id, user_id=data["member2"], status="late"))
    db.session.commit()
    sweep()
    assert LessonProgress.query.filter_by(lesson_id=live.id, user_id=data["member2"]).one().status == "completed"
    assert LessonProgress.query.filter_by(lesson_id=live.id, user_id=data["member"]).first() is None
