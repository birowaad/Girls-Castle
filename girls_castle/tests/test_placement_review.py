"""Trainer assessment after listening: rubric score combined with the automatic scores."""
import json

from app.extensions import db
from app.models import Enrollment, PlacementAttempt, User
from app.placement.scoring import OLD_WEIGHTS, OLD_WEIGHTS_NO_TRANSCRIPT, WEIGHTS, WEIGHTS_NO_TRANSCRIPT, trainer_score, final_score, level_for
from tests.conftest import login
from tests.test_placement_speaking import SPOKE

TASKS = json.dumps([{"id": i, "transcript": "I am Sara and I live in Khartoum because my family works here, but I study English", "seconds": 20} for i in ("q1", "p1", "t1")])


def test_scoring_formula():
    assert trainer_score({"fluency": 5, "pronunciation": 5, "grammar": 5, "vocabulary": 5}) == 100
    assert trainer_score({"fluency": 3, "pronunciation": 4, "grammar": 3, "vocabulary": 2}) == 60
    assert final_score(0, 50, 60, WEIGHTS) == round(50 * .4 + 60 * .6) and final_score(0, 0, 60, WEIGHTS_NO_TRANSCRIPT) == 60
    # tests taken before the speaking-only one keep their weights
    assert final_score(80, 50, 60, OLD_WEIGHTS) == round(80 * .3 + 50 * .2 + 60 * .5)
    assert final_score(80, 0, 60, OLD_WEIGHTS_NO_TRANSCRIPT) == round(80 * .4 + 60 * .6)


def test_trainer_scores_and_final_level(app, client, data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()     # her trainer
    login(client, "member@t.dev")
    client.post("/placement/submit", data={"tasks": TASKS})
    a = PlacementAttempt.query.first()
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    html = client.get("/admin/placements").get_data(as_text=True)
    assert 'name="pronunciation"' in html and f'id="p{a.id}"' in html
    # incomplete rubric is refused
    client.post(f"/admin/placements/{a.id}/confirm", data={"fluency": 4, "level": "auto"})
    assert db.session.get(PlacementAttempt, a.id).status == "submitted"
    # out-of-range value is rejected
    assert client.post(f"/admin/placements/{a.id}/confirm", data={"fluency": 9, "pronunciation": 4, "grammar": 4,
                                                                  "vocabulary": 4}).status_code == 400
    client.post(f"/admin/placements/{a.id}/confirm", data={"fluency": 5, "pronunciation": 5, "grammar": 4, "vocabulary": 4,
                                                           "comment": "Great ideas", "level": "auto"})
    a = db.session.get(PlacementAttempt, a.id)
    assert a.trainer_score == 90 and a.status == "confirmed"
    assert a.final_score == final_score(a.quiz_score, a.speaking_score, 90, WEIGHTS)
    assert a.confirmed_level == level_for(a.final_score)
    assert db.session.get(User, data["member"]).profile.english_level == a.confirmed_level
    # trainer can override the level
    client.post(f"/admin/placements/{a.id}/confirm", data={"fluency": 5, "pronunciation": 5, "grammar": 4, "vocabulary": 4, "level": "A1-A2"})
    assert db.session.get(PlacementAttempt, a.id).confirmed_level == "A1-A2"
    # the member sees the final score, rubric and note
    client.post("/auth/logout"); login(client, "member@t.dev")
    page = client.get(f"/placement/result/{a.id}").get_data(as_text=True)
    assert "Great ideas" in page and str(a.final_score) in page


def test_members_cannot_score(app, client, data):
    login(client, "member@t.dev")
    client.post("/placement/submit", data={"tasks": SPOKE})
    a = PlacementAttempt.query.first()
    r = client.post(f"/admin/placements/{a.id}/confirm", data={"fluency": 5, "pronunciation": 5, "grammar": 5, "vocabulary": 5})
    assert r.status_code in (302, 403)
    assert db.session.get(PlacementAttempt, a.id).trainer_score is None
