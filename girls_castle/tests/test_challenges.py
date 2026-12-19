"""Weekly and monthly challenges in the learning center: admin adds them (YouTube links only), members join,
send their task, the trainer opens a live room and replies; finishing counts towards the Challenge Champion badge."""
from datetime import date, timedelta

from app.extensions import db
from app.models import Challenge, ChallengeEntry, PracticeRoom, MemberAchievement, Achievement, Notification
from tests.conftest import login
from tests.test_voice import Fresh


def _challenge(**kw):
    d = dict(skill="pronunciation", period="weekly", level=None, title_en="TH week", title_ar="أسبوع TH",
             task_en="Record it", task_ar="سجّلي", video_url="https://youtu.be/aqz-KE-bpKQ",
             starts_on=date.today(), ends_on=date.today() + timedelta(days=6), is_published=True)
    d.update(kw)
    c = Challenge(**d)
    db.session.add(c)
    db.session.commit()
    return c


def test_admin_creates_challenge_youtube_only(app, data):
    from app.challenge_schedule import save_slots, load_slots
    save_slots(load_slots(), auto=False)       # no automatic weekly drafts in this test
    db.session.commit()
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    assert a.get("/admin/challenges").status_code == 200
    r = a.post("/admin/challenges", data={"skill": "grammar", "period": "monthly", "title_ar": "شهر القواعد",
                                          "title_en": "Grammar month", "video_url": "https://vimeo.com/123",
                                          "starts_on": date.today().isoformat()})
    assert r.status_code == 200 and Challenge.query.count() == 0             # not YouTube: refused
    r = a.post("/admin/challenges", data={"skill": "grammar", "period": "monthly", "title_ar": "شهر القواعد",
                                          "title_en": "Grammar month", "video_url": "https://www.youtube.com/watch?v=aqz-KE-bpKQ",
                                          "starts_on": date.today().isoformat(), "trainer_id": str(data["trainer"]),
                                          "is_published": "1"})
    assert r.status_code == 302
    c = Challenge.query.one()
    assert c.youtube_id() == "aqz-KE-bpKQ" and c.trainer_id == data["trainer"]
    assert (c.ends_on - c.starts_on).days == 29                                 # monthly default length


def test_starters_are_drafts_hidden_from_members(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    a.post("/admin/challenges/starters")
    assert Challenge.query.count() == 3 and not any(c.is_published for c in Challenge.query)
    assert {c.skill for c in Challenge.query} == {"pronunciation", "shadowing", "grammar"}
    a.post("/admin/challenges/starters")
    assert Challenge.query.count() == 3                                         # not added twice
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    html = m.get("/learning/").get_data(as_text=True)
    assert "Weekly and monthly challenges" in html and "TH week" not in html
    c = Challenge.query.first()
    assert m.get(f"/learning/challenges/{c.id}").status_code == 404


def test_member_board_join_submit_and_badge(app, data):
    cs = [_challenge(title_en=f"Challenge {i}", title_ar=f"تحدي {i}") for i in range(3)]
    _challenge(title_en="Old one", starts_on=date.today() - timedelta(days=20), ends_on=date.today() - timedelta(days=14))
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    html = m.get("/learning/").get_data(as_text=True)
    assert "Challenge 0" in html and "Old one" not in html and "Take the challenge" in html
    page = m.get(f"/learning/challenges/{cs[0].id}").get_data(as_text=True)
    assert 'data-yt="aqz-KE-bpKQ"' in page and "<iframe" not in page          # player loads only on click
    assert "youtube-nocookie.com/embed/" in page
    m.post(f"/learning/challenges/{cs[0].id}/join")
    assert ChallengeEntry.query.filter_by(user_id=data["member"]).one().status == "joined"
    r = m.post(f"/learning/challenges/{cs[0].id}/submit", data={"answer": "", "link": ""})
    assert ChallengeEntry.query.filter_by(user_id=data["member"]).one().status == "joined"   # empty refused
    m.post(f"/learning/challenges/{cs[0].id}/submit", data={"link": "javascript:alert(1)"})
    assert ChallengeEntry.query.filter_by(user_id=data["member"]).one().status == "joined"   # bad link refused
    for c in cs:
        r = m.post(f"/learning/challenges/{c.id}/submit", data={"answer": "I think these three things", "link": "https://drive.google.com/x"})
        assert r.status_code == 302
    assert ChallengeEntry.query.filter_by(user_id=data["member"], status="done").count() == 3
    ach = Achievement.query.filter_by(code="challenge_champion").one()
    assert MemberAchievement.query.filter_by(user_id=data["member"], achievement_id=ach.id).first()
    html = m.get("/learning/").get_data(as_text=True)
    assert "Finished" in html


def test_ended_challenge_takes_no_entries(app, data):
    c = _challenge(starts_on=date.today() - timedelta(days=10), ends_on=date.today() - timedelta(days=3))
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    m.post(f"/learning/challenges/{c.id}/submit", data={"answer": "late"})
    assert ChallengeEntry.query.count() == 0


def test_trainer_opens_room_and_reviews(app, data):
    c = _challenge(trainer_id=data["trainer"])
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    m.post(f"/learning/challenges/{c.id}/submit", data={"answer": "done"})
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.challenge_entry").count() == 1
    assert m.post(f"/learning/challenges/{c.id}/room", data={"minutes": "30"}).status_code == 403   # members can't
    tr = Fresh(app.test_client()); login(tr, "trainer@t.dev")
    r = tr.post(f"/learning/challenges/{c.id}/room", data={"minutes": "45", "capacity": "20"})
    room = PracticeRoom.query.one()
    assert r.status_code == 302 and f"/practice/room/{room.id}" in r.headers["Location"]
    assert room.duration_minutes == 45 and room.capacity == 20 and db.session.get(Challenge, c.id).room_id == room.id
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.challenge_room").count() == 1
    tr.post(f"/learning/challenges/{c.id}/room", data={"minutes": "30"})
    assert PracticeRoom.query.count() == 1                                      # one live room at a time
    assert "Join the room" in m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    page = tr.get(f"/learning/challenges/{c.id}").get_data(as_text=True)
    assert "Send feedback" in page
    e = ChallengeEntry.query.one()
    tr.post(f"/admin/challenges/entry/{e.id}/review", data={"feedback": "Great TH!"})
    e = db.session.get(ChallengeEntry, e.id)
    assert e.status == "reviewed" and e.feedback == "Great TH!"
    assert "Great TH!" in m.get(f"/learning/challenges/{c.id}").get_data(as_text=True)


def test_challenges_in_admin_menu(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    assert "/admin/challenges" in a.get("/admin/").get_data(as_text=True)
