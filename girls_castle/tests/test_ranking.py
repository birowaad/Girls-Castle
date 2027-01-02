"""The points ranking: the same points as on each member's own page, top places only, names only of those who agreed."""
from datetime import datetime, timedelta

from app.extensions import db
from app.journey import contribution, minutes_by_kind, month_start, points, practice_time, week_start
from app.models import (Attendance, Batch, Challenge, ChallengeEntry, CirclePost, Comment, CourseModule, Enrollment, Event,
                        EventRSVP, Lesson, LessonProgress, Post, PracticeRoom, ProgressRecord, Session, StudySession, User, VoiceSession)
from app.models.base import utcnow
from app.ranking import castle, castle_minutes, castle_points, course, course_minutes
from tests.conftest import login, make
from tests.test_voice import Fresh


def _activity(uid, n, days_ago=0):
    db.session.add_all([ProgressRecord(user_id=uid, kind="activity", note=f"x{i}", created_at=utcnow() - timedelta(days=days_ago))
                        for i in range(n)])
    db.session.commit()


def _lessons(data, uid, kinds, late=False):
    b = db.session.get(Batch, data["batch"])
    m = CourseModule(program=b.program, title_en="W", title_ar="أ", position=1)
    for k in kinds:
        ls = Lesson(module=m, kind=k, title_en="L", title_ar="د")
        db.session.add(ls); db.session.flush()
        db.session.add(LessonProgress(user_id=uid, lesson_id=ls.id, status="completed", is_late=late, completed_at=utcnow()))
        db.session.add(ProgressRecord(user_id=uid, kind="activity", note="lesson"))
    db.session.commit()


def test_same_points_as_her_own_page(app, data):
    """Everything that earns points, for two members at once: the grouped count and journey.points() must agree."""
    a, b, now = data["member"], data["member2"], utcnow()
    db.session.get(User, a).created_at = now - timedelta(days=30)
    db.session.get(User, b).created_at = now - timedelta(days=500)
    batch = db.session.get(Batch, data["batch"])
    _lessons(data, a, ["video", "task", "task"]); _lessons(data, b, ["task"], late=True)
    _activity(a, 4); _activity(b, 2, days_ago=70)
    db.session.add(Attendance(session_id=data["session"], user_id=a, status="present"))
    room, course_room = PracticeRoom(title="R", host_id=b), PracticeRoom(title="C", host_id=b)
    db.session.add_all([room, course_room]); db.session.flush()
    old = now - timedelta(hours=5)
    outside = Event(title="Club", starts_at=old, duration_minutes=45, created_by_id=b, is_published=True)
    course_ev = Event(title="Course", starts_at=old, duration_minutes=25, created_by_id=data["trainer"], is_published=True,
                      program_id=batch.program_id, room_id=course_room.id)
    db.session.add_all([outside, course_ev]); db.session.flush()
    db.session.add_all([EventRSVP(event_id=e.id, user_id=u) for e in (outside, course_ev) for u in (a, b) if (e, u) != (outside, b)])
    for uid, r, secs in ((a, room, 725), (b, room, 1430), (a, course_room, 400), (b, course_room, 30)):
        db.session.add(VoiceSession(user_id=uid, room_id=r.id, sid="s", started_at=old, last_beat=old, seconds=secs))
    ch = Challenge(title_en="C", title_ar="ت", skill="grammar", period="weekly", starts_on=now.date(), ends_on=now.date(), is_published=True)
    post = Post(topic_id=data["topic"], author_id=a, body="hi")
    db.session.add_all([ch, post]); db.session.flush()
    db.session.add_all([ChallengeEntry(challenge_id=ch.id, user_id=b, status="done", done_at=now),
                        Comment(post_id=post.id, author_id=b, body="hello"),
                        CirclePost(author_id=a, body="hall"), CirclePost(author_id=b, body="hidden", is_hidden=True),
                        StudySession(user_id=a, program_id=batch.program_id, started_at=old, ended_at=now, minutes=50)])
    db.session.commit()
    total = castle_points()
    for uid in (a, b, data["trainer"]):
        assert total[uid] == points(contribution(db.session.get(User, uid))), uid
    month = castle_points(since=now - timedelta(days=60))
    assert month[a] == total[a] - 4 and month[b] == total[b] - 2 - 52      # without the weeks of membership


def test_top_only_and_hidden_names(app, data):
    users = [make(f"m{i}@t.dev", "member", f"Member{i} Family{i}") for i in range(12)]
    db.session.commit()
    for i, u in enumerate(users):
        _activity(u.id, i + 1)
    b = castle(users[0])
    assert len(b["rows"]) == 10 and b["me"]["place"] == 12 and not b["me"]["in_top"] and b["me"]["to_top"] == 3
    users[11].profile.show_on_honor = False; db.session.commit()
    c = Fresh(app.test_client()); login(c, "m0@t.dev")
    page = c.get("/my-castle/ranking?by=points&lang=en").get_data(as_text=True)
    assert "Member10" in page and "Family10" not in page and "Member11" not in page
    assert "more points to enter" in page and "number 1" not in page       # her place is not told
    c.post("/my-castle/honor/visibility", data={"show": "0", "next": "ranking"})
    assert "Your name is hidden" in c.get("/my-castle/ranking").get_data(as_text=True)


def test_course_ranking_is_for_its_own_batch(app, data):
    a, b, batch = data["member"], data["member2"], db.session.get(Batch, data["batch"])
    db.session.add_all([Enrollment(user_id=u, batch_id=batch.id, status="active") for u in (a, b)])
    _lessons(data, a, ["task", "video"]); _lessons(data, b, ["task"])
    _activity(b, 30)                                  # points from outside the course do not count here
    db.session.add(Attendance(session_id=data["session"], user_id=a, status="present")); db.session.commit()
    assert [(r["user"].id, r["points"]) for r in course(batch)["rows"]] == [(a, 10), (b, 3)]
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    page = c.get(f"/my-castle/ranking?batch={batch.id}&by=points&lang=en").get_data(as_text=True)
    assert "Top students in Speaking Course" in page and "Mona" in page
    other = make("other@t.dev", "member", "Other One"); db.session.commit()
    c = Fresh(app.test_client()); login(c, other.email)
    assert c.get(f"/my-castle/ranking?batch={batch.id}").status_code == 302
    assert "Speaking Course" not in c.get("/my-castle/ranking?lang=en").get_data(as_text=True).split('<main id="main">')[1].split("</main>")[0]


def test_course_student_keeps_the_ranking_after_her_trial(app, data):
    u = db.session.get(User, data["member"]); u.trial_ends_at = utcnow() - timedelta(days=1); db.session.commit()
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    assert c.get("/my-castle/ranking").status_code == 302 and "/my-castle/ranking" not in c.get("/my-castle/streak").get_data(as_text=True)
    db.session.add(Enrollment(user_id=u.id, batch_id=data["batch"], status="active")); db.session.commit()
    assert c.get("/my-castle/ranking").status_code == 200 and "/my-castle/ranking" in c.get("/my-castle/streak").get_data(as_text=True)


def _live(data, started, seconds, status="present", minutes=60):
    """A weekly-plan live lesson in the castle's own room: {user: seconds} measured there, everybody marked."""
    s = Session(batch_id=data["batch"], title="Live", starts_at=started, duration_minutes=minutes)
    m = CourseModule(program_id=data["program"], title_en="W", title_ar="أ", position=9)
    room = PracticeRoom(title="Live", host_id=data["trainer"], kind="live", batch_id=data["batch"])
    db.session.add_all([s, m, room]); db.session.flush()
    db.session.add(Lesson(module=m, kind="reading", slot="live", title_en="L", title_ar="د", session_id=s.id))
    for uid, secs in seconds.items():
        db.session.add(Attendance(session_id=s.id, user_id=uid, status=status))
        if secs:
            db.session.add(VoiceSession(user_id=uid, room_id=room.id, sid=f"l{uid}", started_at=started, last_beat=started, seconds=secs))
    db.session.commit()


def test_a_live_lesson_in_the_castle_room_is_counted_once(app, data):
    """The room measured 40 minutes and the attendance mark must not add the lesson's 60 on top."""
    a, b, batch = data["member"], data["member2"], db.session.get(Batch, data["batch"])
    _live(data, utcnow() - timedelta(hours=3), {a: 40 * 60, b: 2 * 60})       # b: her call failed, the trainer marked her
    for uid, want in ((a, 40), (b, 60)):
        u = db.session.get(User, uid)
        assert practice_time(u)["total"] == castle_minutes(None)[uid] == course_minutes(batch, [uid])[uid] == want
        assert dict(minutes_by_kind(u)) == {"lesson": want}
    # a Google Meet lesson has no measured time: its full length, also when she practised in the castle that day
    db.session.add(Attendance(session_id=data["session"], user_id=a, status="late")); db.session.commit()
    assert course_minutes(batch, [a])[a] == 100


def test_week_and_month_start_on_the_platform_day(app, data):
    friday_night = datetime(2027, 1, 1, 20, 59)                # 23:59 in Riyadh
    assert week_start(friday_night) == datetime(2026, 12, 25, 21) and month_start(friday_night) == datetime(2026, 12, 31, 21)
    assert week_start(friday_night + timedelta(minutes=1)) == datetime(2027, 1, 1, 21)
    assert month_start(friday_night, 1) == datetime(2026, 11, 30, 21)
    uid, now = data["member"], datetime(2027, 1, 3, 12)
    for at, mins in ((datetime(2026, 12, 31, 20), 7), (datetime(2026, 12, 31, 22), 20), (datetime(2027, 1, 2, 9), 30)):
        db.session.add(VoiceSession(user_id=uid, sid=str(mins), started_at=at, last_beat=at, seconds=mins * 60))
    db.session.commit()
    me = db.session.get(User, uid)
    got = {p: castle(me, p, "hours", now=now)["me"]["hours"] for p in ("week", "month", "last", "all")}
    assert got == {"week": 30, "month": 50, "last": 7, "all": 57}


def test_course_student_has_her_place_without_a_name_until_she_agrees(app, data):
    a, b = data["member"], data["member2"]
    db.session.get(Batch, data["batch"]).program.is_published = True
    seat = Enrollment(user_id=a, batch_id=data["batch"], status="active")
    db.session.add(seat)
    for uid, mins in ((a, 90), (b, 30)):
        db.session.add(VoiceSession(user_id=uid, sid="s", started_at=utcnow(), last_beat=utcnow(), seconds=mins * 60))
    db.session.commit()

    def page(email, url="/my-castle/ranking?lang=en"):
        c = Fresh(app.test_client()); login(c, email)
        return c.get(url).get_data(as_text=True).split('<main id="main">')[1].split("</main>")[0]
    for url in ("/my-castle/ranking?lang=en", "/my-castle/ranking?by=points&lang=en", "/my-castle/honor?lang=en"):
        seen = page("member2@t.dev", url)
        assert "Sara" not in seen and f"/members/{a}" not in seen and "A castle member" in seen and "1 h 30 min" in seen and "Mona" in seen
    own = page("member@t.dev")
    assert "Sara" in own and "without your name or picture" in own and "All members (" not in own
    seat.show_points = True; db.session.commit()               # agreed before hours were part of it
    assert "Sara" not in page("member2@t.dev")
    seat.show_hours = True; db.session.commit()
    assert "Sara" in page("member2@t.dev")
    db.session.get(User, a).profile.show_on_honor = False; db.session.commit()
    seen = page("member2@t.dev")                               # she hides herself: no row at all
    assert "Sara" not in seen and "A castle member" not in seen


def test_the_team_sees_every_member_and_members_do_not(app, data):
    make("quiet@t.dev", "member", "Quiet One"); db.session.commit()
    _activity(data["member"], 3)
    for email, sees in (("admin@t.dev", True), ("trainer@t.dev", False), ("member@t.dev", False)):
        c = Fresh(app.test_client()); login(c, email)
        for period in ("week", "month", "last", "all"):
            r = c.get(f"/my-castle/ranking?period={period}&lang=en")
            assert r.status_code == 200 and ("Quiet One" in r.get_data(as_text=True)) is sees, (email, period)


def test_course_tab_shows_points_and_hours(app, data):
    a, batch = data["member"], db.session.get(Batch, data["batch"])
    db.session.add(Enrollment(user_id=a, batch_id=batch.id, status="active")); db.session.commit()
    _lessons(data, a, ["task"]); _live(data, utcnow() - timedelta(hours=3), {a: 45 * 60})
    r = course(batch, by="hours")["rows"][0]
    assert (r["points"], r["hours"]) == (8, 45)
    for email in ("member@t.dev", "admin@t.dev"):
        c = Fresh(app.test_client()); login(c, email)
        page = c.get(f"/my-castle/ranking?batch={batch.id}&lang=en").get_data(as_text=True)
        assert "45 min" in page and ("team only" in page) is (email == "admin@t.dev")
