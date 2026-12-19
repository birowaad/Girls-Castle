"""Tower 2: self-learner achievement level, classmates' progress and the Tower 2 honour board."""
from datetime import date, timedelta

from app.extensions import db
from app.models import Challenge, ChallengeEntry, User
from app.models.base import utcnow
from app.tower2 import achievement, honor_board, classmates
from tests.conftest import login


def _challenges(n=2):
    today = date.today()
    cs = [Challenge(skill="pronunciation", period="weekly", title_en=f"C{i}", title_ar=f"ت{i}", is_published=True,
                    starts_on=today - timedelta(days=1), ends_on=today + timedelta(days=5)) for i in range(n)]
    paid = Challenge(skill="grammar", period="weekly", title_en="Paid", title_ar="مدفوع", is_published=True,
                     starts_on=today, ends_on=today + timedelta(days=5), program_id=1)
    other_level = Challenge(skill="grammar", period="weekly", title_en="C1-C2 only", title_ar="متقدم", level="C1-C2",
                            is_published=True, starts_on=today, ends_on=today + timedelta(days=5))
    db.session.add_all(cs + [paid, other_level])
    db.session.commit()
    return cs


def _done(uid, c, status="done"):
    db.session.add(ChallengeEntry(challenge_id=c.id, user_id=uid, status=status, done_at=utcnow()))
    db.session.commit()


def test_achievement_counts_only_open_free_challenges_for_her_level(app, data):
    cs = _challenges()
    sara = db.session.get(User, data["member"])
    a = achievement(sara)
    assert a["week"]["open"] == 2 and a["week"]["pct"] == 0 and a["week"]["label"] == "new"
    _done(sara.id, cs[0])
    a = achievement(sara)
    assert a["week"]["done"] == 1 and a["week"]["pct"] == 50 and a["week"]["label"] == "middle"


def test_honor_board_ranks_by_discipline_and_respects_privacy(app, client, data):
    cs = _challenges()
    sara, mona = db.session.get(User, data["member"]), db.session.get(User, data["member2"])
    _done(sara.id, cs[0]); _done(sara.id, cs[1], "reviewed"); _done(mona.id, cs[0])
    b = honor_board(me=mona)
    assert [r["name"] for r in b["rows"]] == ["Sara", "Mona"] and b["rows"][0]["done"] == 2
    assert b["me"]["place"] == 2
    assert [r["name"] for r in classmates()] == ["Sara", "Mona"] and classmates()[0]["pct"] == 100
    # Mona hides her name: she leaves the board and the classmates list, but still sees her own progress
    mona.profile.show_on_honor = False
    db.session.commit()
    assert [r["name"] for r in honor_board()["rows"]] == ["Sara"]
    assert [r["name"] for r in classmates()] == ["Sara"]
    login(client, "member2@t.dev")
    page = client.get("/learning/honor").get_data(as_text=True)
    board = page.split('id="t2b-h"')[1].split('id="classmates"')[0]
    assert "Sara" in board and "Sara Member" not in board                     # first names only
    assert "50%" in page                                                      # her own week level
    page = client.get("/learning/").get_data(as_text=True)
    assert 'id="t2-honor"' in page and "Sara" in page


def test_profile_shows_achievement_level(app, client, data):
    cs = _challenges()
    _done(data["member"], cs[0])
    login(client, "member@t.dev")
    page = client.get(f"/my-castle/members/{data['member']}").get_data(as_text=True)
    assert 'id="achievement-level"' in page and "50%" in page
