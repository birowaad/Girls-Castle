"""The speaking test on its public page, without an account (/level), and its way into a new account."""
import io
import json
from datetime import date, timedelta
from unittest import mock

from app.extensions import db
from app.models import (GuestPlacement, GuestPlacementAudio, Notification, PlacementAttempt, PlacementAudio, Program, User)
from app.models.base import utcnow
from app.placement import analyse, guest
from tests.conftest import login
from tests.test_placement_speaking import A2, B1

SIGNUP = dict(full_name="Huda Test", email="huda@t.dev", password="Password123", confirm="Password123", country="sudan",
              telegram_username="huda_test", preferred_language="en", english_level="A1-A2", program_interest="0",
              adult="y", woman="y", guidelines="y")


def _send(client, talks=B1, sound=True):
    tasks = [{"id": i, "transcript": x, "seconds": s} for i, (_, x, s) in zip(("q1", "p1", "t1"), talks)]
    data = {"tasks": json.dumps(tasks)}
    if sound:
        data["audio_1"] = (io.BytesIO(b"her voice"), "task1.webm")
    return client.post("/level/submit", data=data, content_type="multipart/form-data")


def _signup(client, url="/auth/register", **more):
    r = client.post(url, data={**SIGNUP, **more})
    assert r.status_code == 302, r.get_data(as_text=True)
    return r


def test_both_doors_open_the_same_test(app, client, data):
    r = client.get("/placement/?ref=telegram")
    assert r.status_code == 302 and r.location.endswith("/level?ref=telegram")          # a visitor: the public page
    page = client.get("/level").get_data(as_text=True)
    assert 'dir="rtl"' in page and 'data-submit="/level/submit"' in page and "audio/placement/" in page
    assert 'property="og:image"' in page and page.count('data-step="speak"') == 1 and "}'>" in page
    assert 'dir="ltr"' in client.get("/level?lang=en").get_data(as_text=True)[:200]
    login(client, "member@t.dev")
    assert client.get("/level").location.endswith("/placement/")                       # a member: the one inside
    assert 'data-submit="/placement/submit"' in client.get("/placement/").get_data(as_text=True)
    assert _send(client).status_code == 400


def test_a_visitor_gets_her_level_and_the_course_that_fits(app, client, data):
    p = db.session.get(Program, data["program"])
    p.tower = 1
    db.session.commit()
    client.get("/level?ref=Face<book>&lang=en")
    r = _send(client)
    row = GuestPlacement.query.one()
    assert r.json["ok"] and row.source == "facebook" and row.level_known and row.total > 0
    assert PlacementAttempt.query.count() == 0 and Notification.query.count() == 0      # nobody in the team is told yet
    page = client.get(r.json["redirect"])
    html = page.get_data(as_text=True)
    assert "Work on this now" in html and "Speaking Course: Level 2" in html and f"/programs/{p.slug}" in html
    assert "https://t.me/Ibtihaaalll?text=" in html and "result%20is%20B1" in html            # the teacher, with her level
    assert f"test={row.token}" in html and page.headers["X-Robots-Tag"] == "noindex"
    assert client.get(f"/level/r/{row.token}/status").json == {"done": True}
    # someone else with the link sees the level only
    other = app.test_client().get(r.json["redirect"] + "?lang=en").get_data(as_text=True)
    assert "And what is your level?" in other and "Work on this now" not in other and "/delete" not in other
    assert client.get("/level/r/nothing").status_code == 302


def test_beginner_and_advanced_advice(app, data):
    from app.placement.advice import course_for
    with app.test_request_context():
        assert [course_for(c, "x")["card"]["n"] for c in ("A1", "A2", "B1", "B2")] == [1, 1, 2, 2]
        assert course_for("C1", "B2-C1") == {"card": None} and course_for(None, "A1-A2")["card"]["n"] == 1


def test_signing_up_saves_the_test(app, client, data):
    r = _send(client)
    token = GuestPlacement.query.one().token
    form = client.get(f"/auth/register?test={token}&lang=en").get_data(as_text=True)
    assert 'value="B1-B2" selected' in form
    total = GuestPlacement.query.one().total
    r = _signup(client)
    a = PlacementAttempt.query.one()
    assert r.location.endswith(f"/placement/result/{a.id}") and a.total == total and a.user.email == "huda@t.dev"
    assert a.audio_list() == ["", "db:1", ""] and PlacementAudio.query.one().data == b"her voice"
    assert client.get(f"/placement/audio/{a.id}/1").data == b"her voice"
    assert 'id="course"' in client.get(r.location).get_data(as_text=True)
    assert Notification.query.filter_by(user_id=data["admin"], message_key="notif.placement").count() == 1
    assert Notification.query.filter_by(user_id=data["trainer"], message_key="notif.placement").count() == 0   # not her student yet
    row = GuestPlacement.query.one()
    assert row.details is None and row.claimed_at and GuestPlacementAudio.query.count() == 0
    assert client.get("/placement/").status_code == 200


def test_it_follows_her_to_another_browser(app, client, data):
    _send(client)
    token = GuestPlacement.query.one().token
    chrome = app.test_client()
    chrome.get(f"/auth/register?test={token}")
    _signup(chrome)
    assert PlacementAttempt.query.count() == 1
    _signup(client, email="second@t.dev")            # the first browser cannot save the same test again
    assert PlacementAttempt.query.count() == 1


def test_signing_in_follows_the_retake_rules(app, client, data):
    _send(client)
    assert "/placement/result/" in login(client, "member@t.dev").location
    client.post("/auth/logout")
    _send(client, A2)
    assert "/placement/result/" not in login(client, "member@t.dev").location        # her month is not over
    assert PlacementAttempt.query.count() == 1
    client.post("/auth/logout")
    client.get("/level")
    _send(client)
    login(client, "trainer@t.dev")
    assert PlacementAttempt.query.count() == 1


def test_a_failure_never_blocks_signing_in(app, client, data):
    _send(client)
    with mock.patch.object(guest, "claim", side_effect=RuntimeError):
        assert _signup(client).status_code == 302
    assert client.get("/my-castle/").status_code == 200


def test_saved_while_it_is_still_being_heard(app, client, data):
    kicks = []
    with mock.patch.object(analyse, "kick", lambda i, guest=False: kicks.append((i, guest))):
        _send(client)
        row = GuestPlacement.query.one()
        assert "aria-busy" in client.get(f"/level/r/{row.token}").get_data(as_text=True)
        _signup(client)
    a = PlacementAttempt.query.one()
    assert kicks == [(row.id, True), (a.id, False)]
    analyse.run(row.id, guest=True)                  # the first hearing ends late: nothing left to write
    assert GuestPlacement.query.one().details is None
    analyse.run(a.id)
    assert db.session.get(PlacementAttempt, a.id).level_known


def test_old_answers_are_deleted_and_the_count_stays(app, client, data):
    _send(client)
    row = GuestPlacement.query.one()
    assert guest.purge_old() == 0
    row.created_at = utcnow() - timedelta(days=8)
    db.session.commit()
    assert client.get(f"/level/r/{row.token}").status_code == 302                    # closed even before the clean-up
    assert guest.purge_old() == 1 and GuestPlacementAudio.query.count() == 0
    assert GuestPlacement.query.one().details is None and guest.numbers()["tests"] == 1
    _signup(client)
    assert PlacementAttempt.query.count() == 0


def test_she_can_delete_at_once_and_nobody_else_can(app, client, data):
    _send(client)
    token = GuestPlacement.query.one().token
    assert app.test_client().post(f"/level/r/{token}/delete").status_code == 404
    client.post(f"/level/r/{token}/delete")
    assert GuestPlacement.query.one().details is None and GuestPlacementAudio.query.count() == 0


def test_limits(app, client, data):
    for _ in range(guest.PER_BROWSER):
        assert _send(client).status_code == 200
    r = _send(client)
    assert r.status_code == 429 and r.json["message"]
    assert "data-start" not in client.get("/level").get_data(as_text=True)
    app.config["GUEST_TESTS_PER_DAY"] = 3
    visitor = app.test_client()
    assert "data-start" not in visitor.get("/level").get_data(as_text=True)
    assert _send(visitor).status_code == 200                                         # she had begun before it filled up
    app.config["GUEST_TESTS_PER_DAY"] = -guest.LATE_ROOM
    assert _send(app.test_client()).json["error"] == "full"
    assert _send(app.test_client(), [("question", "", 0)], sound=False).status_code == 429


def test_the_team_sees_the_link_and_the_numbers(app, client, data):
    client.get("/level?ref=telegram")
    _send(client)
    boss = app.test_client()
    login(boss, "admin@t.dev")
    page = boss.get("/admin/placements").get_data(as_text=True)
    assert "/level</a>" in page and "telegram" in page
    assert User.query.count() == 5
