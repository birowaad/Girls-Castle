"""Members rating the platform, moderation, "What members say", and the free plan after each placement test."""
import json
from datetime import timedelta

from app.extensions import db
from app.models import User, PlatformReview, PlacementAttempt
from app.models.base import utcnow
from tests.conftest import login


def _age(email, days):
    u = User.query.filter_by(email=email).first()
    u.created_at = utcnow() - timedelta(days=days)
    db.session.commit()
    return u


def test_review_flow_and_moderation(app, client, data):
    _age("member@t.dev", 1)
    login(client, "member@t.dev")
    assert client.get("/my-castle/review").status_code == 302          # too soon
    _age("member@t.dev", 5)
    assert client.get("/my-castle/review").status_code == 200
    assert client.post("/my-castle/review", data={"rating": "9"}).status_code == 400   # stars checked on the server
    r = client.post("/my-castle/review", data={"rating": "5", "ease": "4", "recommend": "yes",
                                                "comment": "I finally speak without fear!", "can_publish": "1"})
    assert r.status_code == 302
    rv = PlatformReview.query.one()
    assert rv.status == "pending" and rv.can_publish and rv.recommend
    assert "I finally speak without fear" not in client.get("/").get_data(as_text=True)   # not before approval
    # a member cannot reach moderation
    assert client.get("/admin/reviews").status_code in (302, 403)
    client.post("/auth/logout")
    admin = app.test_client()
    login(admin, "admin@t.dev")
    page = admin.get("/admin/reviews").get_data(as_text=True)
    assert "I finally speak without fear" in page
    admin.post("/admin/reviews", data={"review_id": rv.id, "status": "approved"})
    assert db.session.get(PlatformReview, rv.id).status == "approved"
    home = app.test_client().get("/").get_data(as_text=True)
    assert "I finally speak without fear" in home
    full = User.query.filter_by(email="member@t.dev").first().full_name
    assert f'<strong>{full.split(" ")[0]}</strong>' in home   # first name only
    assert 'class="cv-marquee' in home   # shown in the moving "What members say" ribbon


def test_private_review_not_shown_and_staff_cannot_review(app, client, data):
    u = _age("member2@t.dev", 10)
    db.session.add(PlatformReview(user_id=u.id, rating=4, comment="private words", can_publish=False, status="approved"))
    db.session.commit()
    assert "private words" not in client.get("/").get_data(as_text=True)
    _age("admin@t.dev", 30)
    login(client, "admin@t.dev")
    assert client.get("/my-castle/review").status_code == 302


def test_free_plan_after_test(app, client, data):
    login(client, "member@t.dev")
    u = User.query.filter_by(email="member@t.dev").first()
    a = PlacementAttempt(user_id=u.id, quiz_score=90, speaking_score=40, total=65, suggested_level="B1-B2",
                         details=json.dumps({"speech_recognised": True, "tasks": []}), audio_files="")
    db.session.add(a); db.session.commit()
    html = client.get(f"/placement/result/{a.id}").get_data(as_text=True)
    assert 'id="plan"' in html and "6-minute-english" in html and "youglish.com" in html
    assert html.count("data-plan-item=") >= 12
    from app.placement.plan import build_plan
    with app.test_request_context():
        assert build_plan(a)["focus"] == "speaking"
        a.speaking_score, a.quiz_score = 90, 40
        assert build_plan(a)["focus"] == "grammar"
        a.confirmed_level = "A1-A2"
        p = build_plan(a)
        assert p["level"] == "A1-A2" and p["minutes"] == 20 and "grammar/a1-a2" in json.dumps(p)
