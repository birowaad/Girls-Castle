"""The record of finished tasks: the course table in the admin area and "What you have done" on her dashboard."""
from datetime import date, timedelta

from app.extensions import db
from app.models import Challenge, ChallengeEntry, CourseModule, Enrollment, Lesson, LessonProgress, Program
from app.models.base import utcnow
from tests.conftest import login


def _setup(data):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    now = utcnow()
    talk = Lesson(module=m, kind="task", title_en="Weekly talk", title_ar="حديث الأسبوع", position=1, review_mode="teacher")
    video = Lesson(module=m, kind="video", title_en="First video", title_ar="الفيديو الأول", position=2)
    later = Lesson(module=m, kind="video", title_en="Hidden video", title_ar="فيديو لاحق", position=3,
                   publish_at=now + timedelta(days=3))
    ch = Challenge(program_id=p.id, skill="shadowing", title_en="Shadow it", title_ar="رددي الجمل", is_published=True,
                   starts_on=date.today() - timedelta(days=3), ends_on=date.today() + timedelta(days=3))
    db.session.add_all([m, talk, video, later, ch])
    for who in ("member", "member2"):
        db.session.add(Enrollment(user_id=data[who], batch_id=data["batch"], status="active"))
    db.session.commit()
    db.session.add_all([
        LessonProgress(user_id=data["member"], lesson_id=talk.id, status="completed", completed_at=now,
                       submission="=My talk text"),
        LessonProgress(user_id=data["member"], lesson_id=video.id, status="completed", completed_at=now - timedelta(days=20)),
        LessonProgress(user_id=data["member2"], lesson_id=video.id, status="started"),
        ChallengeEntry(user_id=data["member"], challenge_id=ch.id, status="done", done_at=now - timedelta(days=2),
                       link="javascript:alert(1)", answer="I repeated it")])
    db.session.commit()
    return p, talk, video, ch




def _log(html):
    return html.split('id="log"')[1]


def test_course_record_lists_each_student(app, client, data):
    p, talk, video, ch = _setup(data)
    login(client, "trainer@t.dev")
    url = f"/admin/programs/{p.id}/done"
    html = client.get(url).get_data(as_text=True)
    summary, log = html.split('id="log"')
    assert "3/3" in summary and "0/3" in summary          # the lesson that has not opened does not count
    assert summary.rindex("Mona Member") < summary.rindex("Sara Member")   # least done first
    assert "Shadow it" in log and "Weekly talk" in log and "First video" in log and "=My talk text" in log
    assert "javascript:" not in log
    assert f"/admin/programs/{p.id}/grading#p" in log     # waits for the trainer's mark
    # the last 7 days leave the old video out
    log = _log(client.get(url + "?days=7").get_data(as_text=True))
    assert "Shadow it" in log and "First video" not in log
    # one student: only her lines, and what she has not done
    html = client.get(url + f"?member={data['member2']}").get_data(as_text=True)
    assert "First video" in html.split('id="log"')[0] and "Weekly talk" not in _log(html)


def test_course_record_download(app, client, data):
    p, *_ = _setup(data)
    db.session.get(LessonProgress, 1).teacher_feedback = "=1+1"
    db.session.commit()
    login(client, "admin@t.dev")
    r = client.get(f"/admin/programs/{p.id}/done?format=csv")
    body = r.get_data(as_text=True)
    assert r.mimetype == "text/csv" and body.count("Sara Member") == 3 and "'=1+1" in body


def test_record_is_for_the_course_team_only(app, client, data):
    p, *_ = _setup(data)
    url = f"/admin/programs/{p.id}/done"
    login(client, "trainer2@t.dev")
    assert client.get(url).status_code == 403
    client.post("/auth/logout")
    login(client, "member@t.dev")
    assert client.get(url).status_code in (302, 403)
    assert client.get("/admin/done-tasks").status_code in (302, 403)


def test_record_is_reachable_from_menu_and_course_pages(app, client, data):
    p, *_ = _setup(data)
    login(client, "admin@t.dev")
    url = f"/admin/programs/{p.id}/done"
    assert client.get("/admin/done-tasks").headers["Location"].endswith(url)
    for page in ("/admin/programs", "/admin/teach", f"/admin/programs/{p.id}/content", f"/admin/programs/{p.id}/daily",
                 f"/admin/programs/{p.id}/weeks", f"/admin/batches/{data['batch']}"):
        html = client.get(page).get_data(as_text=True)
        assert f'href="{url}' in html and 'href="/admin/done-tasks"' in html, page
    assert 'href="/admin/done-tasks" aria-current="page"' in client.get(url).get_data(as_text=True)


def test_member_sees_only_her_own_record(app, client, data):
    p, talk, *_ = _setup(data)
    row = LessonProgress.query.filter_by(lesson_id=talk.id).one()
    row.teacher_score, row.teacher_feedback = 88, "Lovely rhythm"
    db.session.commit()
    login(client, "member@t.dev")
    card = client.get("/my-castle/").get_data(as_text=True).split('id="my-done"')[1].split("</section>")[0]
    assert "Weekly talk" in card and "Shadow it" in card and "88/100" in card
    page = client.get("/my-castle/done").get_data(as_text=True)
    assert "Lovely rhythm" in page and "First video" in page and "Mona Member" not in page
    client.post("/auth/logout")
    login(client, "member2@t.dev")
    card = client.get("/my-castle/").get_data(as_text=True).split('id="my-done"')[1].split("</section>")[0]
    assert "Weekly talk" not in card
