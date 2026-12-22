"""Profile page in the new layout: identity card, events summary, badges, and a private speaking-level card."""
import json

from app.extensions import db
from app.models import User, PlacementAttempt, Achievement, MemberAchievement
from app.models.base import utcnow
from tests.conftest import login


def test_own_profile_shows_summary_badges_and_private_level(app, client, data):
    u = db.session.get(User, data["member"])
    u.profile.occupation, u.profile.city = "Nurse", "Omdurman"
    db.session.add(PlacementAttempt(user_id=u.id, quiz_score=80, speaking_score=60, total=70, suggested_level="B1-B2",
                                    status="confirmed", confirmed_level="B1-B2", final_score=72, reviewed_at=utcnow(),
                                    trainer_rubric=json.dumps({"fluency": 4, "pronunciation": 3, "grammar": 4, "vocabulary": 5}),
                                    details=json.dumps({"tasks": []}), audio_files=""))
    if not Achievement.query.filter_by(code="first_session").first():
        db.session.add(Achievement(code="first_session", name_en="First Session", name_ar="أول جلسة", description_en="d", description_ar="و"))
    db.session.commit()
    login(client, "member@t.dev")
    html = client.get(f"/my-castle/members/{u.id}?lang=en").get_data(as_text=True)
    for s in ["Nurse", "Omdurman", "events-summary", "badge-svg", "72", "5/5", "Update score"]:
        assert s in html, s
    assert client.get(f"/my-castle/members/{u.id}/achievements?b=first_session").status_code == 200


def test_other_members_cannot_see_speaking_scores(app, client, data):
    u = db.session.get(User, data["member"])
    db.session.add(PlacementAttempt(user_id=u.id, quiz_score=80, speaking_score=60, total=70, suggested_level="B1-B2",
                                    status="confirmed", confirmed_level="B1-B2", final_score=72, reviewed_at=utcnow(),
                                    trainer_rubric=json.dumps({"fluency": 4}), details="{}", audio_files=""))
    db.session.commit()
    login(client, "member2@t.dev")
    html = client.get(f"/my-castle/members/{u.id}").get_data(as_text=True)
    assert "class=\"pf-skill\"" not in html and "class=\"pf-level\"" not in html and "/100" not in html


def test_profile_fields_saved(app, client, data):
    login(client, "member@t.dev")
    client.post("/auth/profile", data={"full_name": "Sara Member", "country": "sudan", "preferred_language": "en",
                                       "occupation": "Teacher", "city": "Port Sudan", "weekly_goal_sessions": 2, "telegram_username": "@sara_member"})
    p = db.session.get(User, data["member"]).profile
    assert p.occupation == "Teacher" and p.city == "Port Sudan" and p.open_to_partners is False
