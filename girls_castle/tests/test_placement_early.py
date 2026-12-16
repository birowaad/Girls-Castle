"""Early placement retake for members who practise regularly."""
from datetime import timedelta

from app.extensions import db
from app.models import PlacementAttempt, Achievement, MemberAchievement, VoiceSession
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh


def _attempt(uid, days_ago):
    a = PlacementAttempt(user_id=uid, suggested_level="A2", total=40, created_at=utcnow() - timedelta(days=days_ago))
    db.session.add(a); db.session.commit()
    return a


def _badges(uid, *codes):
    for c in codes:
        db.session.add(MemberAchievement(user_id=uid, achievement_id=Achievement.query.filter_by(code=c).one().id))
    db.session.commit()


def _voice(uid, minutes, days_ago=1):
    t = utcnow() - timedelta(days=days_ago)
    db.session.add(VoiceSession(user_id=uid, sid=f"e{uid}{minutes}{days_ago}", started_at=t, last_beat=t, seconds=minutes * 60))
    db.session.commit()


def test_member_waits_30_days_without_badges_and_practice(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _attempt(data["member"], 10)
    page = c.get("/placement/?lang=en").get_data(as_text=True)
    assert "A shortcut for committed members" in page and 'data-start disabled' in page
    assert c.post("/placement/submit", data={"answers": "[]", "tasks": "[]"}).status_code == 429


def test_badges_alone_are_not_enough(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _attempt(data["member"], 10)
    _badges(data["member"], "consistency_champion", "active_participant")
    _voice(data["member"], 120)
    _voice(data["member"], 600, days_ago=20)          # before her last test: does not count
    assert c.post("/placement/submit", data={"answers": "[]", "tasks": "[]"}).status_code == 429


def test_committed_member_can_retake_early(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _attempt(data["member"], 10)
    _badges(data["member"], "consistency_champion", "active_participant")
    _voice(data["member"], 320)
    page = c.get("/placement/?lang=en").get_data(as_text=True)
    assert "you can retake the test now" in page and 'data-start disabled' not in page
    assert c.post("/placement/submit", data={"answers": "[]", "tasks": "[]"}).status_code == 200
    assert PlacementAttempt.query.filter_by(user_id=data["member"]).count() == 2


def test_early_retake_still_needs_a_week(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    _attempt(data["member"], 3)
    _badges(data["member"], "consistency_champion", "active_participant")
    _voice(data["member"], 400, days_ago=1)
    assert c.post("/placement/submit", data={"answers": "[]", "tasks": "[]"}).status_code == 429
