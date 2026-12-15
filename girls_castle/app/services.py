"""Business logic shared by several blueprints."""
import secrets
from datetime import timedelta

from flask import url_for, current_app
from sqlalchemy import func

from .extensions import db
from .models import (
    Notification, Attendance, Session, Enrollment, Batch, Post, Comment, ProgressRecord,
    Achievement, MemberAchievement, Feedback, Certificate, LearningResource,
)
from .models.base import utcnow

PRESENT = ("present", "late")


def notify(user_id, message_key, link=None, **params):
    db.session.add(Notification(
        user_id=user_id, message_key=message_key, link=link,
        params="|".join(f"{k}={v}" for k, v in params.items()),
    ))


def notify_batch(batch, message_key, link=None, **params):
    for e in batch.enrollments:
        if e.status in ("pending", "active"):
            notify(e.user_id, message_key, link, **params)


def send_mail(to, subject, body):
    """Send mail if SMTP is configured; otherwise log (development)."""
    cfg = current_app.config
    if not cfg.get("MAIL_SERVER"):
        current_app.logger.info("MAIL to %s | %s\n%s", to, subject, body)
        return False
    import smtplib
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["MAIL_FROM"], to, subject
    msg.set_content(body)
    with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"]) as smtp:
        smtp.starttls()
        if cfg.get("MAIL_USERNAME"):
            smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
        smtp.send_message(msg)
    return True


def attended_count(user_id):
    return Attendance.query.filter(Attendance.user_id == user_id, Attendance.status.in_(PRESENT)).count()


def member_stats(user):
    now = utcnow()
    active = [e for e in user.enrollments if e.status in ("pending", "active", "completed")]
    batch_ids = [e.batch_id for e in active if e.status != "withdrawn"]
    past = Session.query.filter(Session.batch_id.in_(batch_ids or [0]), Session.starts_at <= now).count()
    attended = attended_count(user.id)
    rate = round(attended / past * 100) if past else 0
    week_start = now - timedelta(days=now.weekday())
    week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    this_week = (Attendance.query.join(Session)
                 .filter(Attendance.user_id == user.id, Attendance.status.in_(PRESENT), Session.starts_at >= week_start)
                 .count())
    goal = (user.profile.weekly_goal_sessions if user.profile else 2) or 2
    upcoming = (Session.query.filter(Session.batch_id.in_(batch_ids or [0]), Session.starts_at > now)
                .order_by(Session.starts_at).limit(5).all())
    batches = []
    for e in active:
        total = len(e.batch.sessions)
        done = sum(1 for s in e.batch.sessions if s.starts_at <= now)
        batches.append({"enrollment": e, "batch": e.batch, "done": done, "total": total,
                        "pct": round(done / total * 100) if total else 0})
    program_ids = [e.batch.program_id for e in active]
    resources = (LearningResource.query
                 .filter((LearningResource.program_id.is_(None)) | (LearningResource.program_id.in_(program_ids or [0])))
                 .order_by(LearningResource.created_at.desc()).limit(6).all())
    return {
        "attended": attended, "past_sessions": past, "attendance_rate": rate,
        "week_done": this_week, "week_goal": goal, "week_pct": min(round(this_week / goal * 100), 100),
        "upcoming": upcoming, "batches": batches,
        "posts": Post.query.filter_by(author_id=user.id).count(),
        "comments": Comment.query.filter_by(author_id=user.id).count(),
        "activities": ProgressRecord.query.filter_by(user_id=user.id).count(),
        "achievements": MemberAchievement.query.filter_by(user_id=user.id).all(),
        "certificates": Certificate.query.filter_by(user_id=user.id).all(),
        "feedback": Feedback.query.filter_by(user_id=user.id).order_by(Feedback.created_at.desc()).limit(3).all(),
        "notifications": Notification.query.filter_by(user_id=user.id).order_by(Notification.created_at.desc()).limit(6).all(),
        "unread": Notification.query.filter_by(user_id=user.id, is_read=False).count(),
        "resources": resources,
    }


ACHIEVEMENT_RULES = {
    "first_session": lambda s: s["attended"] >= 1,
    "active_participant": lambda s: s["attended"] >= 5,
    "consistency_champion": lambda s: s["attended"] >= 10,
    "discussion_contributor": lambda s: s["posts"] + s["comments"] >= 5,
    "learning_milestone": lambda s: s["activities"] >= 10,
}


def check_achievements(user):
    """Award rule-based achievements. 'speaking_confidence' is awarded by trainers via feedback."""
    stats = {
        "attended": attended_count(user.id),
        "posts": Post.query.filter_by(author_id=user.id).count(),
        "comments": Comment.query.filter_by(author_id=user.id).count(),
        "activities": ProgressRecord.query.filter_by(user_id=user.id).count(),
    }
    owned = {ma.achievement.code for ma in MemberAchievement.query.filter_by(user_id=user.id)}
    for code, rule in ACHIEVEMENT_RULES.items():
        if code not in owned and rule(stats):
            ach = Achievement.query.filter_by(code=code).first()
            if ach:
                db.session.add(MemberAchievement(user_id=user.id, achievement_id=ach.id))
                notify(user.id, "notif.achievement", "/my-castle/", name=ach.name_en, name_ar=ach.name_ar)


def award(user_id, code):
    ach = Achievement.query.filter_by(code=code).first()
    if ach and not MemberAchievement.query.filter_by(user_id=user_id, achievement_id=ach.id).first():
        db.session.add(MemberAchievement(user_id=user_id, achievement_id=ach.id))
        notify(user_id, "notif.achievement", "/my-castle/", name=ach.name_en, name_ar=ach.name_ar)


def new_certificate_code():
    return "GC-" + secrets.token_hex(5).upper()


def platform_stats():
    from .models import User, Program, Report
    return {
        "members": User.query.count(),
        "active_enrollments": Enrollment.query.filter(Enrollment.status.in_(("pending", "active"))).count(),
        "programs": Program.query.count(),
        "open_batches": Batch.query.filter(Batch.status.in_(("open", "running"))).count(),
        "upcoming_sessions": Session.query.filter(Session.starts_at > utcnow()).count(),
        "posts": Post.query.count(),
        "open_reports": Report.query.filter_by(resolved=False).count(),
        "attendance_marks": db.session.query(func.count(Attendance.id)).scalar(),
    }


def course_certificate(user, program):
    """The member's certificate for this course (auto or batch-issued), if any."""
    from .models import Certificate, Batch
    return (Certificate.query.outerjoin(Batch, Certificate.batch_id == Batch.id)
            .filter(Certificate.user_id == user.id,
                    (Certificate.program_id == program.id) | (Batch.program_id == program.id)).first())


def issue_course_certificate(user, program, name=None, issued_by=None, lessons_done=None):
    from .models import Certificate
    cert = course_certificate(user, program)
    if cert:
        return cert
    cert = Certificate(user_id=user.id, program_id=program.id, code=new_certificate_code(),
                       name=(name or user.full_name).replace("(sample)", "").strip()[:90],
                       level=user.profile.english_level if user.profile else None,
                       lessons_done=lessons_done, issued_by_id=issued_by.id if issued_by else None)
    signer = certificate_trainer(program=program, issued_by=issued_by)
    cert.signer_id = signer.id if signer else None
    db.session.add(cert)
    notify(user.id, "notif.certificate", url_for("main.verify_certificate", code=cert.code),
           program=program.name_en, program_ar=program.name_ar)
    return cert


def certificate_trainer(program=None, batch=None, issued_by=None):
    """Who signs as the trainer: the batch's trainer, else the course's lead trainer, else the trainer who issued it."""
    from .models import Instructor
    if batch and batch.instructor:
        return batch.instructor
    if program and program.lead_instructor:
        return program.lead_instructor
    if issued_by is not None:
        return Instructor.query.filter_by(user_id=issued_by.id).first()
    return None


def certificate_signers(cert):
    """(founder, trainer) Instructor rows for the two signature lines. The trainer line is left to the
    academic team when the founder is also the course trainer, so nobody signs twice."""
    from .models import Instructor
    founder = Instructor.query.filter_by(is_founder=True).first()
    trainer = cert.signer or certificate_trainer(program=cert.the_program, batch=cert.batch, issued_by=cert.issued_by)
    if founder and trainer and founder.id == trainer.id:
        trainer = None
    return founder, trainer
