"""The trainer's reactions to finished tasks, and the button that opens a chat with the student."""
from app.extensions import db
from app.models import ChallengeEntry, LessonProgress, Notification, TaskCheer, User
from tests.conftest import login
from tests.test_done_log import _setup

JSON = {"Accept": "application/json"}


def _rows(data):
    p, talk, video, ch = _setup(data)
    prog = LessonProgress.query.filter_by(user_id=data["member"], lesson_id=talk.id).one()
    entry = ChallengeEntry.query.filter_by(user_id=data["member"]).one()
    return p, prog, entry


def test_reaction_and_comment_reach_the_student(app, client, data):
    p, prog, entry = _rows(data)
    login(client, "trainer@t.dev")
    url = f"/admin/cheer/task/{prog.id}"
    assert client.post(url, data={"kind": "heart"}, headers=JSON).json["kind"] == "heart"
    client.post(url, data={"kind": "heart"}, headers=JSON)          # sent twice on a slow connection: still on
    r = client.post(url, data={"kind": "note", "note": "  Lovely   rhythm <b> "}, headers=JSON).json
    assert (r["kind"], r["note"]) == ("heart", "Lovely rhythm <b>")
    assert client.post(f"/admin/cheer/challenge/{entry.id}", data={"kind": "clap"}, headers=JSON).json["ok"]
    assert TaskCheer.query.count() == 2
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.task_cheer").count() == 1
    for page in (f"/admin/programs/{p.id}/done", f"/admin/programs/{p.id}/daily", f"/admin/members/{data['member']}",
                 f"/my-castle/members/{data['member']}"):
        assert client.get(page).status_code == 200, page
    assert 'value="off" data-kind="heart"' in client.get(f"/admin/programs/{p.id}/done").get_data(as_text=True)
    client.post("/auth/logout")
    login(client, "member@t.dev")
    assert "Lovely rhythm" not in client.get(f"/my-castle/members/{data['member']}").get_data(as_text=True)   # calm profile
    html = client.get("/my-castle/done").get_data(as_text=True)
    assert "Lovely rhythm &lt;b&gt;" in html and "❤️" in html and "👏" in html and "data-cheer" not in html
    client.post("/auth/logout")
    login(client, "member2@t.dev")          # private: other students never see it
    assert "Lovely rhythm" not in client.get(f"/my-castle/members/{data['member']}").get_data(as_text=True)


def test_taking_back_and_deleted_recording(app, client, data):
    from app.courses.recording import withdraw
    p, prog, entry = _rows(data)
    login(client, "trainer@t.dev")
    url = f"/admin/cheer/task/{prog.id}"
    client.post(url, data={"kind": "star"}, headers=JSON)
    client.post(url, data={"kind": "off"}, headers=JSON)
    assert TaskCheer.query.count() == 0
    client.post(url, data={"kind": "star"}, headers=JSON)
    withdraw(prog)                          # she sends a new recording: the reaction was about the old one
    assert TaskCheer.query.count() == 0
    assert client.post(url, data={"kind": "star"}, headers=JSON).status_code == 409
    assert client.post(url, data={"kind": "bad"}, headers=JSON).status_code == 400


def test_only_her_own_trainer_reacts_or_sees_the_chat_button(app, client, data):
    p, prog, entry = _rows(data)
    student = db.session.get(User, data["member"])
    student.profile.telegram_username, student.preferred_language = "sara_m", "ar"
    db.session.commit()
    page = f"/my-castle/members/{data['member']}"
    for who, allowed in (("trainer@t.dev", True), ("admin@t.dev", True), ("trainer2@t.dev", False), ("member2@t.dev", False)):
        login(client, who)
        html = client.get(page).get_data(as_text=True)
        assert ("https://t.me/sara_m?text=" in html) is allowed, who
        r = client.post(f"/admin/cheer/task/{prog.id}", data={"kind": "clap"}, headers=JSON)
        assert (r.status_code == 200) is allowed, who
        client.post("/auth/logout")


def test_chat_link_for_phone_and_missing_handle(app, client, data):
    p, *_ = _rows(data)
    db.session.get(User, data["member"]).profile.telegram_username = "+249912345678"
    db.session.commit()
    login(client, "trainer@t.dev")
    html = client.get(f"/admin/programs/{p.id}/done").get_data(as_text=True)
    assert "https://t.me/+249912345678?text=" in html and "No Telegram username yet" in html


def test_reactions_show_on_the_course_and_the_task_page(app, client, data):
    p, prog, entry = _rows(data)
    login(client, "trainer@t.dev")
    client.post(f"/admin/cheer/task/{prog.id}", data={"kind": "star"}, headers=JSON)
    client.post(f"/admin/cheer/task/{prog.id}", data={"kind": "note", "note": "Great talk"}, headers=JSON)
    client.post(f"/admin/cheer/challenge/{entry.id}", data={"kind": "clap"}, headers=JSON)
    client.post("/auth/logout")
    course, lesson = f"/courses/{p.slug}", f"/courses/lesson/{prog.lesson_id}"
    login(client, "member@t.dev")
    html = client.get(course).get_data(as_text=True)
    assert "🌟💬" in html and "From your trainer this week:" in html and "<span>🌟 1</span>" in html
    assert "Great talk" in client.get(lesson).get_data(as_text=True)
    assert 'id="cheers"' in client.get(f"/learning/challenges/{entry.challenge_id}").get_data(as_text=True)
    client.post("/auth/logout")
    login(client, "member2@t.dev")          # her classmate sees neither
    html = client.get(course).get_data(as_text=True)
    assert "cheer-mark" not in html and "cheer-week" not in html
    assert "Great talk" not in client.get(lesson).get_data(as_text=True)


def test_a_trainer_who_takes_the_course_is_a_student_there(app, client, data):
    from app.models import Enrollment
    _rows(data)
    login(client, "trainer@t.dev")
    page = f"/my-castle/members/{db.session.query(User.id).filter_by(email='trainer2@t.dev').scalar()}"
    assert 'id="team-box"' not in client.get(page).get_data(as_text=True)
    db.session.add(Enrollment(user_id=int(page.rsplit("/", 1)[1]), batch_id=data["batch"], status="active"))
    db.session.commit()
    assert 'id="team-box"' in client.get(page).get_data(as_text=True)
