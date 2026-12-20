"""A member sees only the courses she is enrolled in (app/my_courses.py): Tower 1 "My courses", the list of open
courses only for a member with no course, the dashboard and tower card, and the free Tower 2 courses she started."""
from datetime import date, timedelta

from app.extensions import db
from app.models import Enrollment, Batch, Program, CourseModule, Lesson, CourseJoin
from tests.test_voice import Fresh, login


def _seat(user_id, batch_id, status="active"):
    db.session.add(Enrollment(user_id=user_id, batch_id=batch_id, status=status))
    db.session.commit()


def _free(slug, name):
    p = Program(slug=slug, name_en=name, name_ar=name, levels="A1-A2", tower=2)
    m = CourseModule(program=p, title_en="Unit 1", title_ar="الوحدة 1")
    db.session.add_all([p, m, Lesson(module=m, kind="reading", title_en="L1", title_ar="د1", position=0)])
    db.session.commit()
    return p


def test_member_without_course_sees_open_courses(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    listing = c.get("/programs/?lang=en").get_data(as_text=True)
    assert "Speaking Course" in listing and "Debate Club" in listing
    assert c.get("/courses/mine").headers["Location"].endswith("/programs/")


def test_enrolled_member_sees_only_her_course(app, data):
    _seat(data["member"], data["batch"])
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    assert c.get("/programs/").headers["Location"].endswith("/courses/mine")
    assert c.get("/programs/debate-club").headers["Location"].endswith("/courses/mine")   # other courses hidden
    assert c.get("/programs/speaking-course").status_code == 200                           # her own stays open
    mine = c.get("/courses/mine?lang=en").get_data(as_text=True)
    assert "Speaking Course" in mine and "Debate Club" not in mine and "Enrolled now" in mine
    dash = c.get("/my-castle/?lang=en").get_data(as_text=True)
    assert "Debate Club" not in dash and "/courses/mine" in dash
    tower = c.get("/tower/1/?lang=en").get_data(as_text=True)
    assert "/courses/mine" in tower and "Debate Club" not in tower


def test_waiting_seat_counts_and_ended_course_moves_to_previous(app, data):
    _seat(data["member"], data["batch2"], status="pending")
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    mine = c.get("/courses/mine?lang=en").get_data(as_text=True)
    assert "Debate Club" in mine and "Waiting for payment confirmation" in mine and "Speaking Course · " not in mine
    # her seat confirmed, then the batch ends: the course moves to "previous" and the open courses come back
    e = Enrollment.query.filter_by(user_id=data["member"]).one()
    e.status = "active"
    b = db.session.get(Batch, data["batch2"])
    b.start_date, b.end_date, b.status = date.today() - timedelta(days=40), date.today() - timedelta(days=1), "completed"
    db.session.commit()
    mine = c.get("/courses/mine?lang=en").get_data(as_text=True)
    assert "My previous courses" in mine and "You have no current course." in mine
    assert c.get("/programs/?lang=en").status_code == 200


def test_staff_still_see_every_course(app, data):
    c = Fresh(app.test_client()); login(c, "trainer@t.dev")
    assert c.get("/programs/").status_code == 200


def test_free_courses_can_be_taken_together(app, data):
    ph, sh = _free("phonetics", "Phonetics course"), _free("shadowing", "Shadowing course")
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    learn = c.get("/learning/?lang=en").get_data(as_text=True)
    assert "Phonetics course" in learn and "Shadowing course" in learn and "Start this course" in learn
    c.post("/courses/phonetics/join")
    assert CourseJoin.query.filter_by(user_id=data["member"], program_id=ph.id).count() == 1
    learn = c.get("/learning/?lang=en").get_data(as_text=True)
    assert "Phonetics course" in learn and "Shadowing course" in learn     # the other free course stays open to start
    assert c.get("/courses/phonetics").status_code == 200
    c.post("/courses/shadowing/join")                                        # both free courses together
    assert CourseJoin.query.filter_by(user_id=data["member"]).count() == 2
    assert "Start this course" not in c.get("/learning/?lang=en").get_data(as_text=True)
    assert c.get("/courses/shadowing").status_code == 200
    # the trainer's daily board lists the members who started the free course
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    board = a.get(f"/admin/programs/{ph.id}/daily?lang=en").get_data(as_text=True)
    assert "Sara Member" in board and "Mona Member" not in board
    # removing one keeps the other
    c.post("/courses/phonetics/leave")
    assert [j.program_id for j in CourseJoin.query.all()] == [sh.id]
    assert "Start this course" in c.get("/learning/?lang=en").get_data(as_text=True)


def test_join_refuses_paid_course(app, data):
    c = Fresh(app.test_client()); login(c, "member@t.dev")
    assert c.post("/courses/speaking-course/join").status_code == 400
