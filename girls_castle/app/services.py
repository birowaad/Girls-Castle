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


def mail_enabled():
    return bool(current_app.config.get("MAIL_SERVER"))


def send_mail(to, subject, body, reply_to=None, headers=None):
    """Send mail if SMTP is configured; otherwise log (development)."""
    cfg = current_app.config
    if not cfg.get("MAIL_SERVER"):
        current_app.logger.info("MAIL to %s | %s\n%s", to, subject, body)
        return False
    import smtplib
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["MAIL_FROM"], to, subject
    if reply_to:
        msg["Reply-To"] = reply_to
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(body)
    try:   # a slow or broken mail server must not hang or crash the page
        with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=20) as smtp:
            smtp.starttls()
            if cfg.get("MAIL_USERNAME"):
                smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
            smtp.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        current_app.logger.warning("Mail to %s failed: %s", to, exc)
        return False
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
    # the Google Meet link of upcoming lessons is shown only once her payment is confirmed (Tower 1)
    paid_ids = [e.batch_id for e in active if e.paid]
    upcoming = (Session.query.filter(Session.batch_id.in_(paid_ids or [0]), Session.starts_at > now)
                .order_by(Session.starts_at).limit(5).all())
    batches = []
    for e in active:
        lessons = [s for s in e.batch.sessions if (s.kind or "lesson") == "lesson"]   # clinics are extra
        total = len(lessons)
        done = sum(1 for s in lessons if s.starts_at <= now)
        batches.append({"enrollment": e, "batch": e.batch, "done": done, "total": total,
                        "pct": round(done / total * 100) if total else 0})
    program_ids = [e.batch.program_id for e in active if e.paid]
    resources = (LearningResource.query
                 .filter((LearningResource.program_id.is_(None)) | (LearningResource.program_id.in_(program_ids or [0])))
                 .order_by(LearningResource.created_at.desc()).limit(6).all())
    from .courses.completion import issued_early
    notes = notifications_of(user.id)
    return {
        "attended": attended, "past_sessions": past, "attendance_rate": rate,
        "week_done": this_week, "week_goal": goal, "week_pct": min(round(this_week / goal * 100), 100),
        "upcoming": upcoming, "batches": batches,
        "posts": Post.query.filter_by(author_id=user.id).count(),
        "comments": Comment.query.filter_by(author_id=user.id).count(),
        "activities": ProgressRecord.query.filter_by(user_id=user.id).count(),
        "achievements": MemberAchievement.query.filter_by(user_id=user.id).all(),
        "certificates": [c for c in Certificate.query.filter_by(user_id=user.id) if not issued_early(c)],
        "feedback": Feedback.query.filter_by(user_id=user.id).order_by(Feedback.created_at.desc()).limit(3).all(),
        "notifications": notes.order_by(Notification.created_at.desc()).limit(6).all(),
        "unread": notes.filter(Notification.is_read.is_(False)).count(),
        "resources": resources,
    }


def notifications_of(user_id):
    """Her notifications as she sees them: without the ones about a certificate she has not earned yet."""
    from .courses.completion import early_notifications
    q = Notification.query.filter(Notification.user_id == user_id)
    hidden = early_notifications(user_id)
    return q.filter(Notification.id.notin_(hidden)) if hidden else q


def check_achievements(user):
    """Award rule-based badges and update her member title (see journey.py for the rules).
    'speaking_confidence' is awarded by trainers via feedback; 'founding_member' by the launch offer."""
    from .journey import refresh
    refresh(user)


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
