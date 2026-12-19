"""The trainer's daily task board: who finished the tasks that opened on a day, scores, quiet students."""
from datetime import timedelta

from app.extensions import db
from app.models import Program, CourseModule, Lesson, LessonProgress, Enrollment
from app.models.base import utcnow
from app.courses.tasks import local_day
from tests.conftest import login


def _setup(data):
    p = db.session.get(Program, data["program"])
    m = CourseModule(program=p, title_en="W1", title_ar="أ1", position=1)
    now = utcnow()
    t1 = Lesson(module=m, kind="task", title_en="Daily speaking task", title_ar="مهمة المحادثة", position=1,
                quiz="Pick | *a | b", publish_at=now - timedelta(minutes=1))
    t2 = Lesson(module=m, kind="video", title_en="Daily video", title_ar="فيديو اليوم", position=2,
                publish_at=now - timedelta(minutes=1))
    old = Lesson(module=m, kind="reading", title_en="Last week", title_ar="الأسبوع الماضي", position=0,
                 publish_at=now - timedelta(days=7))
    db.session.add_all([m, t1, t2, old])
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active"))
    db.session.add(Enrollment(user_id=data["member2"], batch_id=data["batch"], status="active"))
    db.session.commit()
    db.session.add_all([
        LessonProgress(user_id=data["member"], lesson_id=t1.id, status="completed", score=100, attempts=2,
                       submission="I spoke about my day", completed_at=now),
        LessonProgress(user_id=data["member"], lesson_id=t2.id, status="completed", completed_at=now),
        LessonProgress(user_id=data["member2"], lesson_id=t1.id, status="started", score=0, attempts=1)])
    db.session.commit()
    return p, t1, t2


def test_board_shows_day_and_quiet_students(app, client, data):
    p, t1, t2 = _setup(data)
    login(client, "trainer@t.dev")          # trainer of this course's batch
    page = client.get(f"/admin/programs/{p.id}/daily").get_data(as_text=True)
    assert "Daily speaking task" in page or "مهمة المحادثة" in page
    assert "Last week" not in page and "الأسبوع الماضي" not in page.split('id="quiet"')[0]
    assert "Sara Member" in page and "Mona Member" in page and "I spoke about my day" in page
    assert "2/2" in page                     # Sara did both of today's tasks
    quiet = page.split('id="quiet"')[1]
    assert "Mona Member" in quiet and "Sara Member" not in quiet
    # another day: nothing opened
    other = (local_day(utcnow()) - timedelta(days=2)).isoformat()
    page = client.get(f"/admin/programs/{p.id}/daily?day={other}").get_data(as_text=True)
    assert "Daily speaking task" not in page


def test_board_is_for_the_course_trainer_only(app, client, data):
    p, *_ = _setup(data)
    login(client, "trainer2@t.dev")
    assert client.get(f"/admin/programs/{p.id}/daily").status_code == 403
    client.post("/auth/logout")
    login(client, "member@t.dev")
    assert client.get(f"/admin/programs/{p.id}/daily").status_code in (302, 403)
