"""My plan: the self-study plan every member has from her first day (app/placement/plan.py)."""
import json
import re
from datetime import timedelta

from app.extensions import db
from app.models import PlacementAttempt, User
from app.models.base import utcnow
from tests.conftest import login


def _free_month(data, started_days_ago):
    u = db.session.get(User, data["member"])
    u.membership_status, u.membership_plan = "active", "free"
    u.membership_until = utcnow() + timedelta(days=30 - started_days_ago)
    db.session.commit()


def _open_weeks(html):
    return [i + 1 for i, tag in enumerate(re.findall(r'<details class="plan-week"[^>]*>', html)) if " open" in tag]


def test_a_new_member_finds_her_plan_before_any_test(app, client, data):
    _free_month(data, 0)
    login(client, "member@t.dev")
    assert 'href="/my-castle/plan"' in client.get("/my-castle/").get_data(as_text=True)
    page = client.get("/my-castle/plan").get_data(as_text=True)
    assert 'data-plan="level-B1-B2"' in page and 'href="/placement/"' in page       # her account's level, and the test
    assert "/grammar/b1-b2" in page and 'href="/coach/"' in page                     # where to look when she is stuck
    assert _open_weeks(page) == [1]


def test_the_plan_opens_at_her_week_and_follows_her_test(app, client, data):
    _free_month(data, 9)
    a = PlacementAttempt(user_id=data["member"], quiz_score=0, speaking_score=30, total=30, suggested_level="A1-A2",
                         details=json.dumps({"v": 2, "state": "done", "speech_recognised": True, "tasks": [],
                                             "criteria": {"grammar": 20, "fluency": 60}}))
    db.session.add(a)
    db.session.commit()
    login(client, "member@t.dev")
    page = client.get("/my-castle/plan").get_data(as_text=True)
    assert f'data-plan="{a.id}"' in page and "Focus: grammar" in page and "/grammar/a1-a2" in page
    assert _open_weeks(page) == [2]


def test_a_test_without_a_level_keeps_the_account_level(app, client, data):
    a = PlacementAttempt(user_id=data["member"], quiz_score=0, speaking_score=0, total=0, suggested_level="B1-B2",
                         details=json.dumps({"v": 2, "state": "working", "since": utcnow().isoformat(), "speech_recognised": False,
                                             "tasks": []}))
    db.session.add(a)
    db.session.commit()
    login(client, "member@t.dev")
    page = client.get("/my-castle/plan").get_data(as_text=True)                      # still being heard
    assert 'data-plan="level-B1-B2"' in page and "will change when your test result is ready" in page
    a.details = json.dumps({"v": 2, "state": "done", "speech_recognised": False, "tasks": []})
    db.session.commit()
    page = client.get("/my-castle/plan").get_data(as_text=True)                      # no level came out: the test again
    assert "will change when your test result is ready" not in page and 'href="/placement/"' in page


def test_the_plan_needs_an_account(app, client, data):
    assert client.get("/my-castle/plan").status_code == 302
