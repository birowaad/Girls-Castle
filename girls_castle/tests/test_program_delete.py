"""Admin > Programs: icon cards, delete with a confirmation page, archive instead when members have data in it."""
from datetime import date, timedelta

from app.extensions import db
from app.models import (Program, Batch, Enrollment, Session, Attendance, CourseModule, Lesson, LessonProgress, Event,
                        EventRSVP, DailyChallenge, Challenge, Celebration, CelebrationCheer, LearningResource,
                        Certificate, User, EventTemplate, LessonFile, Assignment, Feedback, ProgressRecord,
                        ContestAward, SkillRequest, TelegramImport, CoachMessage, SavedEvent, ReminderLog)
from app.models.base import utcnow
from tests.conftest import login


def _club(data):
    """Debate Club (program 2) loaded with everything a programme can carry, but no paid seat."""
    p = Program.query.filter_by(slug="debate-club").first()
    b = db.session.get(Batch, data["batch2"])
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status="pending"))
    s = Session(batch=b, title="Warm-up", starts_at=utcnow())
    db.session.add(s)
    db.session.flush()
    db.session.add(Attendance(session_id=s.id, user_id=data["member2"], status="present"))
    m = CourseModule(program_id=p.id, title_en="U1", title_ar="و1", position=1)
    db.session.add(m)
    db.session.flush()
    ls = Lesson(module_id=m.id, title_en="L1", title_ar="د1", kind="video")
    db.session.add(ls)
    db.session.flush()
    ev = Event(kind="official", title="Debate night", starts_at=utcnow() + timedelta(days=2),
               created_by_id=data["admin"], program_id=p.id, lesson_id=ls.id)
    db.session.add(ev)
    db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["member2"]))
    db.session.add(DailyChallenge(day=date.today(), program_id=p.id, prompt_en="Talk", prompt_ar="تحدثي"))
    db.session.add(Challenge(skill="speaking", title_en="C", title_ar="ت", starts_on=date.today(),
                             ends_on=date.today() + timedelta(days=7), program_id=p.id, is_published=True))
    cel = Celebration(user_id=data["member2"], kind="presentation", code="1", scope="course", program_id=p.id)
    db.session.add(cel)
    db.session.flush()
    db.session.add(CelebrationCheer(celebration_id=cel.id, user_id=data["member"]))
    seat = Enrollment.query.filter_by(batch_id=b.id).one()
    tpl = EventTemplate(title="Weekly", local_time="18:00", host_id=data["admin"], program_id=p.id)
    db.session.add(tpl)
    db.session.flush()
    ev.template_id = tpl.id
    db.session.add_all([
        LessonFile(lesson_id=ls.id, kind="pdf"), Assignment(batch_id=b.id, title="Essay"),
        Feedback(user_id=data["member"], author_id=data["admin"], batch_id=b.id),
        ProgressRecord(user_id=data["member"], kind="note", enrollment_id=seat.id),
        ContestAward(user_id=data["member"], tower=1, week_start=date.today(), code="GCX1", batch_id=b.id,
                     enrollment_id=seat.id),
        SkillRequest(user_id=data["member"], skill="grammar", body="help", batch_id=b.id, session_id=s.id),
        TelegramImport(program_id=p.id, items="[]"),
        CoachMessage(user_id=data["member"], day=date.today(), role="user", body="hi", program_id=p.id),
        SavedEvent(event_id=ev.id, user_id=data["member"]),
        ReminderLog(event_id=ev.id, user_id=data["member"], kind="24h"),
    ])
    db.session.get(User, data["member"]).profile.program_interest_id = p.id
    db.session.commit()
    return p.id


def test_programs_page_shows_icon_cards(client, data):
    login(client, "admin@t.dev")
    html = client.get("/admin/programs").get_data(as_text=True)
    assert 'class="pg-card' in html and 'class="aico"' in html
    assert f'/admin/programs/{data["program"]}/delete' in html
    assert f'/admin/programs/{data["program"]}/archive' in html
    assert "admin-cards.css" in html


def test_delete_needs_confirmation_page_then_removes_everything(client, data):
    pid = _club(data)
    login(client, "admin@t.dev")
    page = client.get(f"/admin/programs/{pid}/delete").get_data(as_text=True)
    assert "pg-btn-del" in page                         # allowed: nobody paid, no certificate, no progress
    r = client.post(f"/admin/programs/{pid}/delete")
    assert r.status_code == 302
    assert db.session.get(Program, pid) is None
    assert Batch.query.filter_by(program_id=pid).count() == 0
    assert Enrollment.query.filter_by(batch_id=data["batch2"]).count() == 0
    assert Session.query.filter_by(batch_id=data["batch2"]).count() == 0
    assert Attendance.query.count() == 0
    assert CourseModule.query.filter_by(program_id=pid).count() == 0 and Lesson.query.count() == 0
    assert Event.query.count() == 0 and EventRSVP.query.count() == 0
    assert DailyChallenge.query.count() == 0
    assert Celebration.query.count() == 0 and CelebrationCheer.query.count() == 0
    assert LearningResource.query.filter_by(title_en="Debate only").count() == 0
    assert LearningResource.query.filter_by(title_en="Public").count() == 1   # resources for everyone stay
    ch = Challenge.query.one()                          # kept, but hidden: must not turn into a free Tower 2 one
    assert ch.program_id is None and ch.is_published is False
    assert EventTemplate.query.count() == 0 and LessonFile.query.count() == 0 and Assignment.query.count() == 0
    assert TelegramImport.query.count() == 0 and SavedEvent.query.count() == 0 and ReminderLog.query.count() == 0
    assert Feedback.query.one().batch_id is None and ProgressRecord.query.one().enrollment_id is None
    assert ContestAward.query.one().batch_id is None and SkillRequest.query.one().session_id is None
    assert CoachMessage.query.one().program_id is None
    assert db.session.get(User, data["member"]).profile.program_interest_id is None
    assert db.session.get(Program, data["program"]) is not None              # the other programme is untouched
    assert db.session.get(Batch, data["batch"]) is not None


def test_paid_members_mean_archive_only(client, data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active"))
    db.session.commit()
    pid = data["program"]
    login(client, "admin@t.dev")
    page = client.get(f"/admin/programs/{pid}/delete").get_data(as_text=True)
    assert "pg-btn-del" not in page and f"/admin/programs/{pid}/archive" in page
    assert client.post(f"/admin/programs/{pid}/delete").status_code == 409
    assert db.session.get(Program, pid) is not None
    client.post(f"/admin/programs/{pid}/archive")
    assert db.session.get(Program, pid).is_published is False
    client.post(f"/admin/programs/{pid}/archive")       # and back
    assert db.session.get(Program, pid).is_published is True


def test_certificates_or_progress_also_block_delete(client, data):
    pid = _club(data)
    ls = Lesson.query.first()
    db.session.add(LessonProgress(user_id=data["member2"], lesson_id=ls.id, status="completed"))
    db.session.commit()
    login(client, "admin@t.dev")
    assert client.post(f"/admin/programs/{pid}/delete").status_code == 409
    LessonProgress.query.delete()
    db.session.add(Certificate(user_id=data["member2"], program_id=pid, code="GC-TEST-1"))
    db.session.commit()
    assert client.post(f"/admin/programs/{pid}/delete").status_code == 409


def test_trainer_cannot_delete_or_archive(client, data):
    login(client, "trainer@t.dev")
    assert client.get(f"/admin/programs/{data['program']}/delete").status_code == 403
    assert client.post(f"/admin/programs/{data['program']}/archive").status_code == 403
