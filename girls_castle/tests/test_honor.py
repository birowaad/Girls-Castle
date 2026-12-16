"""Wall of honour, cheers, the monthly ranking and the opt-out."""
from datetime import timedelta

from app.extensions import db
from app.honor import celebrate, check_streak, leaderboard, wall
from app.journey import refresh, update_rank
from app.models import User, VoiceSession, Celebration, CelebrationCheer, Notification, Attendance, Session
from app.models.base import utcnow
from tests.conftest import login, make
from tests.test_voice import Fresh


def _voice(uid, minutes, when=None):
    t = when or utcnow()
    db.session.add(VoiceSession(user_id=uid, sid=f"h{uid}-{minutes}-{t.timestamp()}", started_at=t, last_beat=t,
                                seconds=minutes * 60))
    db.session.commit()


def test_badge_celebrated_and_shown_to_other_members(app, client, data):
    _voice(data["member"], 601)                       # 10 speaking hours
    refresh(db.session.get(User, data["member"])); db.session.commit()
    c = Celebration.query.filter_by(user_id=data["member"], kind="badge").all()
    assert {x.code for x in c} == {"speaking_hours_10"}      # speaking_hour_1 is not celebrated publicly
    refresh(db.session.get(User, data["member"])); db.session.commit()
    assert Celebration.query.filter_by(user_id=data["member"], kind="badge").count() == 1   # once only
    login(client, "member2@t.dev")
    page = client.get("/my-castle/honor?lang=en").get_data(as_text=True)
    assert "Sara Member" in page and "Wall of honour" in page
    dash = client.get("/my-castle/").get_data(as_text=True)
    assert "honor-card" in dash and "Sara Member" in dash


def test_streak_and_rank_celebrations(app, data):
    u = db.session.get(User, data["member"])
    check_streak(u, 9)
    db.session.commit()
    assert {c.code for c in Celebration.query.filter_by(user_id=u.id, kind="streak")} == {"4", "8"}
    check_streak(u, 9); db.session.commit()
    assert Celebration.query.filter_by(user_id=u.id, kind="streak").count() == 2
    u.profile.rank = "resident"; u.created_at = utcnow() - timedelta(days=30); db.session.commit()
    _voice(u.id, 700)
    update_rank(u); db.session.commit()
    assert Celebration.query.filter_by(user_id=u.id, kind="rank").first() is not None
    # trainers and admins are not celebrated
    t = db.session.get(User, data["trainer"])
    assert celebrate(t, "streak", 4) is None


def test_leaderboard_month_order_optout_and_my_place(app, data):
    m1, m2 = db.session.get(User, data["member"]), db.session.get(User, data["member2"])
    m3 = make("member3@t.dev", "member", "Huda Member"); db.session.commit()
    _voice(m1.id, 30); _voice(m2.id, 90); _voice(m3.id, 60)
    _voice(m1.id, 500, when=utcnow().replace(day=1) - timedelta(days=3))     # last month: not in this month's board
    b = leaderboard(me=m1)
    assert [r["user"].full_name for r in b["rows"]] == ["Mona Member", "Huda Member", "Sara Member"]
    assert b["me"]["place"] == 3 and b["me"]["minutes"] == 30
    last = leaderboard(offset=1, limit=3)
    assert [r["user"].id for r in last["rows"]] == [m1.id]
    m2.profile.show_on_honor = False; db.session.commit()
    assert [r["user"].full_name for r in leaderboard()["rows"]] == ["Huda Member", "Sara Member"]
    # staff time never ranks
    _voice(data["trainer"], 999)
    assert data["trainer"] not in [r["user"].id for r in leaderboard()["rows"]]


def test_course_leaderboard_uses_its_own_sessions(app, data):
    s = db.session.get(Session, data["session"]); s.starts_at = utcnow() - timedelta(minutes=1)
    db.session.add(Attendance(session_id=s.id, user_id=data["member2"], status="present"))
    db.session.commit()
    _voice(data["member"], 300)
    rows = leaderboard(program_id=data["program"])["rows"]
    assert [r["user"].id for r in rows] == [data["member2"]] and rows[0]["minutes"] == 60


def test_cheer_toggle_notifies_once(app, client, data):
    c = celebrate(db.session.get(User, data["member"]), "streak", 4); db.session.commit()
    login(client, "member2@t.dev")
    client.post(f"/my-castle/honor/{c.id}/cheer")
    assert CelebrationCheer.query.filter_by(celebration_id=c.id).count() == 1
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.cheer").count() == 1
    client.post(f"/my-castle/honor/{c.id}/cheer")      # take it back
    assert CelebrationCheer.query.filter_by(celebration_id=c.id).count() == 0


def test_opt_out_hides_wall_and_staff_can_hide(app, data):
    client = Fresh(app.test_client())
    c = celebrate(db.session.get(User, data["member"]), "streak", 4); db.session.commit()
    assert wall() == [c]
    login(client, "member@t.dev")
    client.post("/my-castle/honor/visibility", data={"show": "0"})
    assert db.session.get(User, data["member"]).profile.show_on_honor is False and wall() == []
    page = client.get("/my-castle/honor?lang=en").get_data(as_text=True)
    assert "Show my name on the wall" in page
    client.post("/my-castle/honor/visibility", data={"show": "1"})
    assert wall() == [c]
    # a member cannot hide other people's moments; staff can
    assert client.post(f"/my-castle/honor/{c.id}/hide").status_code == 403
    admin = Fresh(app.test_client()); login(admin, "admin@t.dev")
    admin.post(f"/my-castle/honor/{c.id}/hide")
    assert wall() == []
