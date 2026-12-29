"""The contests: Tower 1 = the course contest (whole course), Tower 2 = the weekly contest (free challenges);
winners get 20% off a course."""
from datetime import date, timedelta

from app import contest
from app.extensions import db
from app.models import (Batch, Challenge, ChallengeEntry, ContestAward, CourseModule, Enrollment, Lesson, LessonProgress,
                        Attendance, Notification, PracticeRoom, Session, User, VoiceSession)
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh


def _course_week(data):
    """A lesson released this week and the batch's live session; Sara finishes both, Mona does neither."""
    b = db.session.get(Batch, data["batch"])
    s = db.session.get(Session, data["session"])
    sunday = contest.week_start(s.starts_at.date())
    m = CourseModule(program_id=data["program"], title_en="M", title_ar="م")
    ls = Lesson(module=m, kind="task", title_en="Task", title_ar="مهمة", publish_at=s.starts_at - timedelta(minutes=1))
    db.session.add_all([m, ls])
    b.capacity = 5
    for uid in (data["member"], data["member2"]):
        db.session.add(Enrollment(user_id=uid, batch_id=b.id, status="active"))
    db.session.flush()
    db.session.add(LessonProgress(user_id=data["member"], lesson_id=ls.id, status="completed", completed_at=utcnow(),
                                  submission="My careful answer"))
    db.session.add(Attendance(session_id=s.id, user_id=data["member"], status="present"))
    db.session.add(Attendance(session_id=s.id, user_id=data["member2"], status="late"))
    db.session.commit()
    return b, sunday


def _admin(client):
    c = Fresh(client.application.test_client())
    login(c, "admin@t.dev")
    return c


def test_tower1_most_points_first(app, data):
    b, sunday = _course_week(data)
    w = contest.course_contest(b)
    sara, mona = w["rows"]
    assert sara["user"].id == data["member"] and sara["place"] == 1 and sara["tasks"]
    assert sara["points"] == 5 + 3 and mona["points"] == 5 and mona["place"] == 2      # session + task; session only
    assert mona["late"] == 1 and mona["live_ok"] == 0


def test_tower1_finishing_first_does_not_beat_more_points(app, client, data):
    """Abeer 2026-12-22: the discount goes to the student with the most points, one per batch."""
    b, sunday = _course_week(data)
    m = CourseModule(program_id=data["program"], title_en="M2", title_ar="م")
    extra = [Lesson(module=m, kind="video", title_en=f"V{i}", title_ar="ف") for i in range(3)]
    db.session.add_all([m, *extra])
    db.session.flush()
    for ls in extra:
        db.session.add(LessonProgress(user_id=data["member2"], lesson_id=ls.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    top, second = contest.course_contest(b)["rows"]
    assert top["user"].id == data["member2"] and top["points"] == 11 and second["points"] == 8
    a = _admin(client)
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "winner": [data["member"]]})
    assert ContestAward.query.count() == 0
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "winner": [data["member2"]]})
    assert ContestAward.query.one().user_id == data["member2"]


def test_tower1_shared_top_the_admin_chooses_one(app, client, data):
    b, sunday = _course_week(data)
    task = Lesson.query.filter_by(title_en="Task").one()
    db.session.add(LessonProgress(user_id=data["member2"], lesson_id=task.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    assert [r["place"] for r in contest.course_contest(b)["rows"]] == [1, 1]
    a = _admin(client)
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "winner": [data["member"], data["member2"]]})
    assert ContestAward.query.count() == 0
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "winner": [data["member2"]]})
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "winner": [data["member"]]})
    assert ContestAward.query.one().user_id == data["member2"]


def test_admin_awards_discount_and_it_follows_the_seat(app, client, data):
    b, sunday = _course_week(data)
    a = _admin(client)
    page = a.get(f"/admin/contest?tower=1&batch={b.id}&week={sunday}").get_data(as_text=True)
    assert "Sara Member" in page and "My careful answer" in page
    r = a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "week": sunday, "winner": [data["member"]],
                                             "judged": "y"})
    assert r.status_code == 302
    award = ContestAward.query.one()
    assert award.percent == 20 and award.code.startswith("GC20-") and award.status == "issued" and award.tower == 1
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.contest_won_1").count() == 1
    # someone outside the batch cannot be picked
    outsider = User.query.filter_by(email="trainer2@t.dev").first()
    assert a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "week": sunday, "winner": [outsider.id],
                                                "judged": "y"}).status_code == 400

    # not usable on the batch she won it in; used on the next course
    assert not award.usable_for(b) and award.usable_for(db.session.get(Batch, data["batch2"]))
    m = Fresh(app.test_client())
    login(m, "member@t.dev")
    assert "GC20-" in m.get("/tower/1/").get_data(as_text=True)
    m.post(f"/programs/batch/{data['batch2']}/enroll")
    e = Enrollment.query.filter_by(user_id=data["member"], batch_id=data["batch2"]).one()
    db.session.refresh(award)
    assert award.status == "reserved" and award.enrollment_id == e.id
    # withdrawn before payment -> back to her; asked again -> reserved again
    m.post(f"/programs/batch/{data['batch2']}/withdraw")
    db.session.refresh(award)
    assert award.status == "issued" and award.enrollment_id is None
    m.post(f"/programs/batch/{data['batch2']}/enroll")
    db.session.refresh(award)
    assert award.status == "reserved"

    assert award.code in a.get(f"/admin/batches/{data['batch2']}").get_data(as_text=True)
    a.post(f"/admin/enrollments/{e.id}/active")
    db.session.refresh(award)
    assert award.status == "used" and award.used_at is not None


def test_award_goes_on_an_unpaid_seat_she_already_asked_for(app, client, data):
    b, sunday = _course_week(data)
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch2"], status="pending"))
    db.session.commit()
    _admin(client).post("/admin/contest/award", data={"tower": "1", "batch": b.id, "week": sunday,
                                                      "winner": [data["member"]], "judged": "y"})
    assert ContestAward.query.one().status == "reserved"


def test_too_many_winners_refused(app, client, data):
    b, sunday = _course_week(data)
    _admin(client).post("/admin/contest/award", data={"tower": "1", "batch": b.id, "week": sunday, "judged": "y",
                                                      "winner": [data["member"], data["member2"], 1, 2]})
    assert ContestAward.query.count() == 0


def test_tower2_challenges_week(app, client, data):
    sunday = contest.week_start()
    host = data["trainer"]
    room = PracticeRoom(title="Live", host_id=host, created_at=utcnow() - timedelta(hours=1))
    db.session.add(room)
    db.session.flush()
    c1 = Challenge(skill="pronunciation", period="weekly", title_en="P", title_ar="ن", starts_on=sunday,
                   ends_on=sunday + timedelta(days=6), is_published=True, room_id=room.id)
    c2 = Challenge(skill="grammar", period="weekly", title_en="G", title_ar="ق", starts_on=sunday,
                   ends_on=sunday + timedelta(days=6), is_published=True)
    db.session.add_all([c1, c2])
    db.session.flush()
    for c in (c1, c2):
        db.session.add(ChallengeEntry(challenge_id=c.id, user_id=data["member"], status="done", done_at=utcnow(),
                                      answer="done"))
    db.session.add(ChallengeEntry(challenge_id=c1.id, user_id=data["member2"], status="joined"))
    db.session.add(VoiceSession(user_id=data["member"], room_id=room.id, sid="x1", started_at=room.created_at + timedelta(minutes=3),
                                seconds=600))
    db.session.commit()
    w = contest.challenges_week(sunday)
    top = w["rows"][0]
    assert top["user"].id == data["member"] and top["eligible"] and top["done"] == 2 and top["live_ok"] == 1
    assert not w["rows"][1]["eligible"]

    a = _admin(client)
    assert "Sara Member" in a.get(f"/admin/contest?tower=2&week={sunday}").get_data(as_text=True)
    a.post("/admin/contest/award", data={"tower": "2", "week": sunday, "winner": [data["member"]], "judged": "y"})
    award = ContestAward.query.one()
    assert award.tower == 2 and award.batch_id is None
    assert award.usable_for(db.session.get(Batch, data["batch"]))     # any Tower 1 course
    m = Fresh(app.test_client())
    login(m, "member@t.dev")
    page = m.get("/learning/").get_data(as_text=True)
    assert "Contest of the week" in page and award.code in page and "a women-only space" in page


def test_banner_shows_rules_in_both_towers(app, client, data):
    client = Fresh(client)
    login(client, "member@t.dev")
    client.get("/lang/ar")
    t1 = client.get("/tower/1/").get_data(as_text=True)
    assert "مسابقة الكورس" in t1 and "مسابقة الأسبوع" not in t1 and "صاحبة أعلى نقاط في الدفعة" in t1
    assert "فائزات" not in t1 and "السرعة" not in t1
    assert "الكورس كاملًا" in t1
    t2 = client.get("/learning/").get_data(as_text=True)
    assert "تنجزين كل تحديات هذا الأسبوع" in t2


def test_contest_page_is_admin_only(app, client, data):
    client = Fresh(client)
    login(client, "trainer@t.dev")
    assert client.get("/admin/contest").status_code in (302, 403)


def test_cancel_releases_the_seat(app, client, data):
    b, sunday = _course_week(data)
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch2"], status="pending"))
    db.session.commit()
    a = _admin(client)
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "week": sunday, "winner": [data["member"]],
                                         "judged": "y"})
    award = ContestAward.query.one()
    a.post(f"/admin/contest/award/{award.id}/cancel", data={"next": "https://evil.example/"})
    db.session.refresh(award)
    assert award.status == "cancelled" and award.enrollment_id is None


def test_course_contest_counts_the_whole_course_and_one_winner_per_batch(app, client, data):
    """Abeer 2026-12-20: Tower 1's contest is per course, not per week: a lesson released weeks ago still counts,
    the admin page has no week navigation, and a batch has one winner (Abeer 2026-12-22)."""
    b, sunday = _course_week(data)
    m = CourseModule(program_id=data["program"], title_en="Old", title_ar="قديم")
    old = Lesson(module=m, kind="video", title_en="Old one", title_ar="قديم", publish_at=utcnow() - timedelta(days=40))
    db.session.add_all([m, old])
    db.session.commit()
    rows = contest.course_contest(b)["rows"]
    sara = next(r for r in rows if r["user"].id == data["member"])
    assert sara["total"] == 2 and sara["done"] == 1 and sara["points"] == 8      # the old lesson is part of the course
    db.session.add(LessonProgress(user_id=data["member"], lesson_id=old.id, status="completed", completed_at=utcnow()))
    db.session.commit()
    assert next(r for r in contest.course_contest(b)["rows"] if r["user"].id == data["member"])["points"] == 10

    a = _admin(client)
    page = a.get(f"/admin/contest?tower=1&batch={b.id}").get_data(as_text=True)
    assert "Previous week" not in page and "Sara Member" in page
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "winner": [data["member"]], "judged": "y"})
    award = ContestAward.query.one()
    assert award.week_start == contest.contest_key(b) and award.batch_id == b.id
    # the same student cannot win the same course twice
    a.post("/admin/contest/award", data={"tower": "1", "batch": b.id, "winner": [data["member"]], "judged": "y"})
    assert ContestAward.query.count() == 1
