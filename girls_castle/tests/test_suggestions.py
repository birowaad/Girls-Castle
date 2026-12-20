"""Members' improvement suggestions: the survey, spam limits, admin decisions and the GitHub issue mirror."""
import json

from app import suggestions as gh
from app.extensions import db
from app.models import Suggestion, Notification
from tests.conftest import login

GOOD = {"category": "feature", "area": "practice", "title": "Session reminder",
        "body": "Please send a reminder one hour before each session, it would help a lot.", "importance": "3"}


class FakeGitHub:
    """Records the calls instead of reaching api.github.com."""

    def __init__(self, issue=None, fail=False):
        self.calls, self.issue, self.fail = [], issue or {"labels": [{"name": "suggestion"}, {"name": "pending-review"}],
                                                          "state": "open"}, fail

    def __call__(self, method, path="", payload=None):
        if self.fail:
            raise gh.GitHubError("GitHub 401: bad token")
        self.calls.append((method, path, payload))
        if method == "POST" and path == "":
            return {"number": 7, "html_url": "https://github.com/x/y/issues/7"}
        if method == "GET":
            return self.issue
        return {}


def _on(app, monkeypatch, fake):
    app.config.update(SUGGESTIONS_GITHUB_TOKEN="t", SUGGESTIONS_GITHUB_REPO="x/y")
    monkeypatch.setattr(gh, "_call", fake)


def test_member_sends_suggestion_without_github(client, data, app):
    login(client, "member@t.dev")
    r = client.post("/my-castle/suggest", data=GOOD, follow_redirects=True)
    assert r.status_code == 200
    s = Suggestion.query.one()
    assert (s.status, s.category, s.importance, s.issue_number) == ("pending", "feature", 3, None)
    assert Notification.query.filter_by(user_id=data["admin"], message_key="notif.suggestion").count() == 1
    assert "Session reminder" in client.get("/my-castle/suggest").get_data(as_text=True)


def test_issue_created_without_personal_details(client, data, app, monkeypatch):
    fake = FakeGitHub()
    _on(app, monkeypatch, fake)
    login(client, "member@t.dev")
    body = dict(GOOD, body="Contact me sara@mail.com or +966 55 123 4567 and ask @someone about reminders.")
    client.post("/my-castle/suggest", data=body)
    s = Suggestion.query.one()
    assert (s.issue_number, s.issue_url) == (7, "https://github.com/x/y/issues/7")
    method, path, payload = fake.calls[0]
    assert method == "POST" and payload["title"].startswith(f"[{s.ref}]")
    assert set(payload["labels"]) >= {"suggestion", "pending-review", "type: feature"}
    text = json.dumps(payload, ensure_ascii=False)
    assert "Sara" not in text and "member@t.dev" not in text and "sara@mail.com" not in text and "123 4567" not in text
    assert "@\u200bsomeone" in payload["body"]


def test_github_failure_keeps_suggestion_and_error(client, data, app, monkeypatch):
    _on(app, monkeypatch, FakeGitHub(fail=True))
    login(client, "member@t.dev")
    client.post("/my-castle/suggest", data=GOOD)
    s = Suggestion.query.one()
    assert s.issue_number is None and "401" in s.sync_error


def test_spam_guards(client, data, app):
    login(client, "member@t.dev")
    assert client.post("/my-castle/suggest", data=dict(GOOD, body="short")).status_code == 400
    assert client.post("/my-castle/suggest", data=dict(GOOD, category="hack")).status_code == 400
    client.post("/my-castle/suggest", data=dict(GOOD, website="http://spam"))      # honeypot: silently dropped
    assert Suggestion.query.count() == 0
    client.post("/my-castle/suggest", data=GOOD)
    assert client.post("/my-castle/suggest", data=GOOD).status_code == 400          # same title again today
    app.config["SUGGESTIONS_PER_DAY"] = 2
    client.post("/my-castle/suggest", data=dict(GOOD, title="Second idea"))
    assert client.post("/my-castle/suggest", data=dict(GOOD, title="Third idea")).status_code == 400
    assert Suggestion.query.count() == 2


def test_guest_must_log_in(client, data):
    assert client.get("/my-castle/suggest").status_code == 302


def test_admin_approves_and_github_follows(client, data, app, monkeypatch):
    fake = FakeGitHub()
    _on(app, monkeypatch, fake)
    s = Suggestion(user_id=data["member"], category="feature", area="general", title="Idea", body="x" * 30,
                   issue_number=7, issue_url="u")
    db.session.add(s)
    db.session.commit()
    login(client, "member@t.dev")
    assert client.get("/admin/suggestions").status_code == 403
    client.post("/auth/logout")
    login(client, "admin@t.dev")
    assert "Idea" in client.get("/admin/suggestions").get_data(as_text=True)
    client.post("/admin/suggestions", data={"suggestion_id": s.id, "action": "approved", "note": "Great, building it"})
    s = db.session.get(Suggestion, s.id)
    assert (s.status, s.admin_note, s.reviewed_by_id) == ("approved", "Great, building it", data["admin"])
    patch = next(p for m, path, p in fake.calls if m == "PATCH")
    assert "approved" in patch["labels"] and "pending-review" not in patch["labels"] and patch["state"] == "open"
    assert any(m == "POST" and path.endswith("/comments") for m, path, p in fake.calls)
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.suggestion_approved").count() == 1

    fake.calls.clear()
    client.post("/admin/suggestions", data={"suggestion_id": s.id, "action": "rejected"})
    patch = next(p for m, path, p in fake.calls if m == "PATCH")
    assert patch["state"] == "closed" and patch["state_reason"] == "not_planned"


def test_pull_status_from_github(client, data, app, monkeypatch):
    fake = FakeGitHub(issue={"labels": [{"name": "suggestion"}, {"name": "approved"}], "state": "open"})
    _on(app, monkeypatch, fake)
    s = Suggestion(user_id=data["member"], category="problem", area="general", title="Bug", body="y" * 30, issue_number=7)
    db.session.add(s)
    db.session.commit()
    login(client, "admin@t.dev")
    client.post("/admin/suggestions", data={"action": "pull"})
    assert db.session.get(Suggestion, s.id).status == "approved"


def test_status_from_issue():
    f = gh.status_from_issue
    assert f({"labels": [], "state": "open"}, "pending") == "pending"
    assert f({"labels": [{"name": "rejected"}], "state": "open"}, "pending") == "rejected"
    assert f({"labels": [], "state": "closed", "state_reason": "completed"}, "approved") == "done"
    assert f({"labels": [], "state": "closed", "state_reason": "not_planned"}, "pending") == "rejected"
