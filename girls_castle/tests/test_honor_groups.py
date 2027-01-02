"""The groups on the wall of honour: members by plan, each course alone, names of course students only when they agree."""
from datetime import datetime, timedelta

from app.extensions import db
from app.honor_groups import goal, groups, week_start
from app.models import Batch, Enrollment, HonorClap, Notification, PracticeRoom, User, VoiceSession
from app.models.base import utcnow
from tests.conftest import login, make
from tests.test_ranking import _activity, _lessons
from tests.test_voice import Fresh


def _page(app, email):
    c = Fresh(app.test_client()); login(c, email)
    r = c.get("/my-castle/honor?lang=en")
    assert r.status_code == 200
    return c, r.get_data(as_text=True).split('<main id="main">')[1].split("</main>")[0]


def _setup(data):
    """member = student of the course; member2 = not in a course."""
    db.session.get(Batch, data["batch"]).program.is_published = True
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active"))
    _lessons(data, data["member"], ["task", "video"])
    _activity(data["member2"], 7)


def _by_key(uid):
    return {g["key"]: g for g in groups(db.session.get(User, uid))}


def test_each_group_is_ranked_alone(app, data):
    _setup(data)
    key = f"b{data['batch']}"
    g = _by_key(data["member2"])
    assert [r["user"].id for r in g["castle"]["rows"]] == [data["member2"]] and g["castle"]["mine"]
    assert key not in g                                    # nobody agreed and too few students for percentages
    g = _by_key(data["member"])
    assert list(g)[0] == key and g[key]["mine"] and g[key]["points"] == 5 and g[key]["rows"] == []
    assert not g["castle"]["mine"]
    # a seat that is not confirmed, or a course that has not started, leaves her with the castle's members
    e = Enrollment.query.filter_by(user_id=data["member"]).one()
    e.status = "pending"; db.session.commit()
    assert _by_key(data["member"])["castle"]["mine"]
    e.status = "active"; e.batch.start_date += timedelta(days=5); db.session.commit()
    assert _by_key(data["member"])["castle"]["mine"]


def test_name_leaves_the_course_only_when_she_agrees(app, data):
    _setup(data)
    _, page = _page(app, "member2@t.dev")
    assert "Sara" not in page and "Mona" in page
    c, page = _page(app, "member@t.dev")
    assert "Yes, show my progress" in page
    url = f"/my-castle/honor/course/{data['batch']}"
    c.post(url, data={"show": "1"})
    _, page = _page(app, "member2@t.dev")
    assert "Sara" in page and "5 points" in page and "Speaking Course" in page
    assert "more points to enter" not in page
    c.post("/my-castle/honor/visibility", data={"show": "0"})      # hiding her name wins over the agreement
    assert "Sara" not in _page(app, "member2@t.dev")[1]
    c.post("/my-castle/honor/visibility", data={"show": "1"})
    c.post(url, data={"show": "0"})
    assert "Sara" not in _page(app, "member2@t.dev")[1]
    other = Fresh(app.test_client()); login(other, "member2@t.dev")
    assert other.post(url, data={"show": "1"}).status_code == 404


def test_course_student_opens_it_after_her_trial(app, data):
    _setup(data)
    db.session.get(User, data["member"]).trial_ends_at = utcnow() - timedelta(days=1); db.session.commit()
    _, page = _page(app, "member@t.dev")
    assert "Mona" in page and "/my-castle/members/" not in page     # members' own pages stay closed to her


def test_clap_once_a_day_for_a_shown_name(app, data):
    _setup(data)
    c, _ = _page(app, "member@t.dev")
    for _ in range(2):
        assert c.post(f"/my-castle/honor/clap/{data['member2']}", data={"group": "castle"}).status_code == 302
    assert HonorClap.query.count() == 1
    n = Notification.query.filter_by(user_id=data["member2"], message_key="notif.clap").one()
    assert "Sara" in n.params and "Member" not in n.params
    other = Fresh(app.test_client()); login(other, "member2@t.dev")
    assert other.post(f"/my-castle/honor/clap/{data['member']}").status_code == 404      # her name does not show
    assert other.post(f"/my-castle/honor/clap/{data['member2']}").status_code == 404     # not herself
    assert "You cheered Mona today" in _page(app, "member@t.dev")[1]


def test_top_only(app, data):
    users = [make(f"m{i}@t.dev", "member", f"Name{i} F") for i in range(12)]
    db.session.commit()
    for i, u in enumerate(users):
        _activity(u.id, i + 1)
    g = _by_key(users[0].id)["castle"]
    assert len(g["rows"]) == 10 and not g["me"]["in_top"] and g["me"]["to_top"] == 3


def test_week_starts_on_saturday_and_the_goal_follows_last_week(app, data):
    assert week_start(datetime(2027, 1, 1, 12)) == datetime(2026, 12, 25, 21)       # Friday -> Saturday 26 Dec, Riyadh
    assert week_start(datetime(2027, 1, 1, 21)) == datetime(2027, 1, 1, 21)
    now = datetime(2027, 1, 5, 12)
    from app.models import ProgressRecord
    db.session.add_all([ProgressRecord(user_id=data["member"], kind="activity", note="x", created_at=now - timedelta(days=d))
                        for d in [7] * 200 + [1] * 110])
    db.session.commit()
    assert goal(db.session.get(User, data["member"]), now) == {"pct": 50, "mine": 110}
    assert goal(db.session.get(User, data["member2"]), now) == {"pct": 50, "mine": 0}


def test_the_team_opens_both_pages(app, data):
    _setup(data)
    for email in ("admin@t.dev", "trainer@t.dev"):
        c, page = _page(app, email)
        assert "Mona" in page and "Your group" not in page
        assert c.get("/my-castle/ranking").status_code == 200


def _voice(uid, minutes, room=None):
    t = utcnow()
    db.session.add(VoiceSession(user_id=uid, room_id=room, sid=f"{uid}-{room}", started_at=t, last_beat=t, seconds=minutes * 60))


def test_hours_beside_points_and_her_choice_of_order(app, data):
    third = make("m3@t.dev", "member", "Huda Third"); db.session.commit()
    _activity(data["member2"], 30); _voice(data["member2"], 20)
    _voice(third.id, 90); db.session.commit()
    viewer = db.session.get(User, third.id)
    castle = {by: groups(viewer, by=by)[0] for by in ("points", "hours")}
    assert [r["user"].id for r in castle["points"]["rows"]] == [data["member2"], third.id]
    assert [(r["user"].id, r["hours"]) for r in castle["hours"]["rows"]] == [(third.id, 90), (data["member2"], 20)]
    from app.journey import practice_time
    assert castle["hours"]["hours"] == practice_time(viewer)["month"]
    c, page = _page(app, "m3@t.dev")
    page = page.split('id="groups"')[1]                 # above it, the whole castle is ordered by hours
    assert "1 h 30 min" in page and page.index("Mona") < page.index("Huda")
    page = c.get("/my-castle/honor?by=hours&lang=en").get_data(as_text=True).split('id="groups"')[1]
    assert page.index("Huda") < page.index("Mona")
    assert c.get("/my-castle/honor?by=x").get_data(as_text=True).split('id="groups"')[1].index("Huda") < page.index("Mona")   # kept


def test_course_hours_are_of_the_course_only_and_need_her_agreement(app, data):
    _setup(data)
    pair, other = PracticeRoom(title="P", host_id=data["member"], kind="pair", batch_id=data["batch"]), PracticeRoom(title="O", host_id=data["member"])
    db.session.add_all([pair, other]); db.session.flush()
    small = PracticeRoom(title="S", host_id=data["member"], parent_id=pair.id)
    db.session.add(small); db.session.flush()
    _voice(data["member"], 25, pair.id); _voice(data["member"], 10, small.id); _voice(data["member"], 300, other.id)
    seat = Enrollment.query.filter_by(user_id=data["member"]).one()
    seat.show_points = True                                     # agreed when only points were shown
    db.session.commit()
    key, viewer = f"b{data['batch']}", db.session.get(User, data["member2"])
    by = lambda who, order: {g["key"]: g for g in groups(who, by=order)}
    assert by(viewer, "points")[key]["rows"][0]["hours"] is None and key not in by(viewer, "hours")
    g = by(db.session.get(User, data["member"]), "points")[key]
    assert g["hours"] == 35 and g["ask_hours"]
    c, page = _page(app, "member@t.dev")
    assert "Yes, show my hours" in page
    c.post(f"/my-castle/honor/course/{data['batch']}", data={"show": "1"})
    assert by(viewer, "hours")[key]["rows"][0]["hours"] == 35
    c.post(f"/my-castle/honor/course/{data['batch']}", data={"show": "0"})
    assert key not in by(viewer, "hours") and key not in by(viewer, "points")
