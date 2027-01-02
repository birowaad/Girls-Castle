"""Deleting and archiving a programme from Admin > Programs.

A programme is tied to a lot: batches (seats, sessions, attendance), course content (units, lessons, files), events,
daily challenges, weekly challenges, celebrations, certificates... Deleting it for good is only allowed while no
member has data in it: no paid seat (active/completed), no certificate and no lesson progress. Otherwise the team
can only archive it: it is hidden from members (is_published = False) and everything stays, so it can come back.
"""
from flask import render_template, redirect, url_for, flash, abort, request

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import (Program, Batch, Enrollment, Session, Attendance, CourseModule, Lesson, LessonProgress,
                      LessonFile, Event, EventRSVP, SavedEvent, EventTemplate, ReminderLog, DailyChallenge,
                      CoachMessage, Challenge, Celebration, CelebrationCheer, TelegramImport, MemberProfile,
                      LearningResource, Assignment, Feedback, Certificate, ProgressRecord, ContestAward,
                      SkillRequest, CirclePost, CourseFeedback, CourseFeedbackAnswer, CourseFeedbackGrant,
                      CourseFeedbackAlert, CourseReview, CourseReviewLog, PAID_ENROLLMENT)
from ..courses.circle_extras import files_of
from ..storage import collect_keys, delete_keys
from .routes import bp, STAFF, _confirm


def _ids(q):
    return [row[0] for row in q.all()] or [0]


def program_usage(program):
    """Counts shown on the confirmation page, and whether a permanent delete is allowed."""
    batch_ids = _ids(db.session.query(Batch.id).filter(Batch.program_id == program.id))
    lesson_ids = _ids(db.session.query(Lesson.id).join(CourseModule).filter(CourseModule.program_id == program.id))
    seats = Enrollment.query.filter(Enrollment.batch_id.in_(batch_ids))
    u = {
        "batches": len(program.batches),
        "paid": seats.filter(Enrollment.status.in_(PAID_ENROLLMENT)).count(),
        "pending": seats.filter(Enrollment.status.notin_(PAID_ENROLLMENT)).count(),
        "modules": CourseModule.query.filter_by(program_id=program.id).count(),
        "lessons": len([i for i in lesson_ids if i]),
        "learners": db.session.query(LessonProgress.user_id).filter(LessonProgress.lesson_id.in_(lesson_ids))
                              .distinct().count(),
        "certificates": Certificate.query.filter((Certificate.program_id == program.id)
                                                 | (Certificate.batch_id.in_(batch_ids))).count(),
        "sessions": Session.query.filter(Session.batch_id.in_(batch_ids)).count(),
        "events": Event.query.filter(Event.program_id == program.id).count(),
        "challenges": Challenge.query.filter(Challenge.program_id == program.id).count(),
        "daily": DailyChallenge.query.filter(DailyChallenge.program_id == program.id).count(),
        "resources": LearningResource.query.filter(LearningResource.program_id == program.id).count(),
    }
    u["can_delete"] = not (u["paid"] or u["certificates"] or u["learners"])
    return u


def delete_program(program):
    """Remove the programme and everything that only belongs to it. Returns the stored file keys to purge
    after the commit. Explicit queries (not only ORM cascades) so it works the same on SQLite and PostgreSQL."""
    pid = program.id
    batch_ids = _ids(db.session.query(Batch.id).filter(Batch.program_id == pid))
    session_ids = _ids(db.session.query(Session.id).filter(Session.batch_id.in_(batch_ids)))
    seat_ids = _ids(db.session.query(Enrollment.id).filter(Enrollment.batch_id.in_(batch_ids)))
    module_ids = _ids(db.session.query(CourseModule.id).filter(CourseModule.program_id == pid))
    lesson_ids = _ids(db.session.query(Lesson.id).filter(Lesson.module_id.in_(module_ids)))
    event_ids = _ids(db.session.query(Event.id).filter(Event.program_id == pid))
    template_ids = _ids(db.session.query(EventTemplate.id).filter(EventTemplate.program_id == pid))
    purge = collect_keys(LessonFile.query.filter(LessonFile.lesson_id.in_(lesson_ids)).all())
    purge += [(store, [key]) for store, key in files_of(CirclePost.query.filter(CirclePost.batch_id.in_(batch_ids)))]
    nosync = {"synchronize_session": False}

    # rows elsewhere that only point at this programme: keep them, drop the link
    Event.query.filter(Event.lesson_id.in_(lesson_ids)).update({Event.lesson_id: None}, **nosync)
    for model in (Event, EventTemplate):
        model.query.filter(model.batch_id.in_(batch_ids)).update({model.batch_id: None}, **nosync)
    Event.query.filter(Event.template_id.in_(template_ids)).update({Event.template_id: None}, **nosync)
    CoachMessage.query.filter(CoachMessage.program_id == pid).update({CoachMessage.program_id: None}, **nosync)
    MemberProfile.query.filter(MemberProfile.program_interest_id == pid).update(
        {MemberProfile.program_interest_id: None}, **nosync)
    Feedback.query.filter(Feedback.batch_id.in_(batch_ids)).update({Feedback.batch_id: None}, **nosync)
    ProgressRecord.query.filter(ProgressRecord.enrollment_id.in_(seat_ids)).update(
        {ProgressRecord.enrollment_id: None}, **nosync)
    ContestAward.query.filter(ContestAward.batch_id.in_(batch_ids)).update({ContestAward.batch_id: None}, **nosync)
    ContestAward.query.filter(ContestAward.enrollment_id.in_(seat_ids)).update(
        {ContestAward.enrollment_id: None}, **nosync)
    SkillRequest.query.filter(SkillRequest.batch_id.in_(batch_ids)).update({SkillRequest.batch_id: None}, **nosync)
    SkillRequest.query.filter(SkillRequest.session_id.in_(session_ids)).update(
        {SkillRequest.session_id: None}, **nosync)
    # A Tower 1 weekly challenge without its course would turn into a free Tower 2 one: hide it instead.
    Challenge.query.filter(Challenge.program_id == pid).update(
        {Challenge.program_id: None, Challenge.is_published: False}, **nosync)

    feedback_ids = _ids(db.session.query(CourseFeedback.id).filter(CourseFeedback.batch_id.in_(batch_ids)))
    review_ids = _ids(db.session.query(CourseReview.id).filter(CourseReview.program_id == pid))
    # rows that only make sense inside this programme
    for model, cond in (
        (CourseFeedbackAnswer, CourseFeedbackAnswer.feedback_id.in_(feedback_ids)),
        (CourseFeedback, CourseFeedback.id.in_(feedback_ids)),
        (CourseFeedbackGrant, CourseFeedbackGrant.batch_id.in_(batch_ids)),
        (CourseFeedbackAlert, CourseFeedbackAlert.batch_id.in_(batch_ids)),
        (CourseReviewLog, CourseReviewLog.review_id.in_(review_ids)), (CourseReview, CourseReview.id.in_(review_ids)),
        (EventRSVP, EventRSVP.event_id.in_(event_ids)), (SavedEvent, SavedEvent.event_id.in_(event_ids)),
        (ReminderLog, ReminderLog.event_id.in_(event_ids)), (Event, Event.id.in_(event_ids)),
        (EventTemplate, EventTemplate.id.in_(template_ids)),
        (LessonProgress, LessonProgress.lesson_id.in_(lesson_ids)), (LessonFile, LessonFile.lesson_id.in_(lesson_ids)),
        (Lesson, Lesson.id.in_(lesson_ids)), (CourseModule, CourseModule.id.in_(module_ids)),
        (Attendance, Attendance.session_id.in_(session_ids)), (Session, Session.id.in_(session_ids)),
        (Assignment, Assignment.batch_id.in_(batch_ids)), (Enrollment, Enrollment.id.in_(seat_ids)),
        (DailyChallenge, DailyChallenge.program_id == pid), (LearningResource, LearningResource.program_id == pid),
        (TelegramImport, TelegramImport.program_id == pid),
    ):
        model.query.filter(cond).delete(**nosync)
    cel_ids = _ids(db.session.query(Celebration.id).filter(Celebration.program_id == pid))
    CelebrationCheer.query.filter(CelebrationCheer.celebration_id.in_(cel_ids)).delete(**nosync)
    Celebration.query.filter(Celebration.id.in_(cel_ids)).delete(**nosync)
    Batch.query.filter(Batch.id.in_(batch_ids)).delete(**nosync)
    Program.query.filter(Program.id == pid).delete(**nosync)
    db.session.expire_all()
    return purge


@bp.route("/programs/<int:program_id>/delete", methods=["GET", "POST"])
@role_required(*STAFF)
def program_delete(program_id):
    program = db.get_or_404(Program, program_id)
    usage = program_usage(program)
    if request.method == "POST":
        _confirm()
        if not usage["can_delete"]:
            abort(409)   # members have data in it: archive only
        name = program.name_ar
        purge = delete_program(program)
        db.session.commit()
        delete_keys(purge)   # stored videos/PDFs go only after the rows are gone
        flash(t("admin.program_deleted", name=name), "info")
        return redirect(url_for("admin.programs"))
    return render_template("admin/program_delete.html", program=program, usage=usage, confirm=ConfirmForm())


@bp.route("/programs/<int:program_id>/archive", methods=["POST"])
@role_required(*STAFF)
def program_archive(program_id):
    """Archive (hide from members, keep everything) or bring back an archived programme."""
    _confirm()
    program = db.get_or_404(Program, program_id)
    program.is_published = not program.is_published
    db.session.commit()
    flash(t("admin.program_restored" if program.is_published else "admin.program_archived"), "success")
    return redirect(url_for("admin.programs"))
