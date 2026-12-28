"""When a course is really finished: the one rule behind the certificate, its notification and the "course done" medal.

Lessons open day by day, so "every open lesson is done" is true for any student who keeps up, from the first day.
A course is finished only when
    - every lesson of the course is done, the ones still to open included (a free course: also the ones waiting for a
      date; a paid course: a lesson nobody gave a date is left out, the batch ended without it), and
    - for a paid course, her batch has ended (its end date has come, or the team marked it completed).
"""
from datetime import datetime, time, timedelta

from ..extensions import db
from ..models.base import utcnow
from .tasks import LOCAL_OFFSET, local_day


def _over(batch, now):
    return batch is None or batch.status == "completed" or local_day(now) >= batch.end_date


def state(user_id, program, now=None):
    """{"finished": bool, "done", "total": lessons that count so far, "left": of those, not done yet,
        "ends_on": the batch's end date while it is still running, otherwise None}"""
    from ..models import LessonProgress
    from .progress import _batch
    now = now or utcnow()
    batch = None if program.is_free else _batch(user_id, program)
    lessons = [ls for m in program.modules for ls in m.lessons
               if program.is_free or ls.week_no or not ls.is_held()]
    done = {i for (i,) in db.session.query(LessonProgress.lesson_id).filter(
        LessonProgress.user_id == user_id, LessonProgress.status == "completed",
        LessonProgress.lesson_id.in_([ls.id for ls in lessons] or [0]))}
    over = _over(batch, now)
    return {"finished": bool(lessons) and over and len(done) == len(lessons), "done": len(done), "total": len(lessons),
            "left": len(lessons) - len(done), "ends_on": None if over else batch.end_date}


def issued_early(cert):
    """The member claimed this certificate herself before her batch ended (possible before this rule existed). It is
    kept but shown only to the team, until she renews it at the real end of the course.
    Certificates the team issued are never early: that is the team's decision."""
    if cert.issued_by_id or cert.batch_id:
        return False
    return _before_end(cert.user_id, cert.the_program, cert.created_at)


def _before_end(user_id, program, when):
    from ..models import Batch, Enrollment, PAID_ENROLLMENT
    from .week_plan import plan_batch
    if program is None or program.is_free:
        return False
    # every batch she took: a certificate from a batch that had ended stays good when she joins the course again
    batches = (Batch.query.join(Enrollment, Enrollment.batch_id == Batch.id)
               .filter(Batch.program_id == program.id, Enrollment.user_id == user_id,
                       Enrollment.status.in_(PAID_ENROLLMENT)).all()) or [b for b in [plan_batch(program)] if b]
    return bool(batches) and not any(_over(b, when) for b in batches)


def early_notifications(user_id):
    """Ids of her certificate notifications sent before her batch ended: they announce a certificate she has not
    earned yet, so her pages leave them out (services.notifications_of) until delete_early_notifications removes
    them."""
    from urllib.parse import unquote
    from ..models import Certificate, Notification, Program
    out = []
    for n in Notification.query.filter(Notification.user_id == user_id, Notification.message_key.in_(
            ("notif.certificate_ready", "notif.certificate"))):
        link = unquote(n.link or "")
        if n.message_key == "notif.certificate":
            cert = Certificate.query.filter_by(code=link.rsplit("/", 1)[-1]).first()
            early = cert is not None and issued_early(cert)
        else:
            slug = link.partition("/courses/")[2].rpartition("/certificate")[0]
            early = _before_end(user_id, Program.query.filter_by(slug=slug).first(), n.created_at)
        if early:
            out.append(n.id)
    return out


def delete_early_notifications():
    """Delete, from every account, the certificate notifications sent before the batch ended (Abeer, 2026-12-28).
    Those of students who really finished, and of certificates the team issued, stay. New ones are no longer sent, so
    after the first run there is nothing left to delete. Returns how many were deleted."""
    from ..models import Notification
    users = [uid for (uid,) in db.session.query(Notification.user_id).filter(Notification.message_key.in_(
        ("notif.certificate_ready", "notif.certificate"))).distinct()]
    ids = [i for uid in users for i in early_notifications(uid)]
    n = Notification.query.filter(Notification.id.in_(ids)).delete(synchronize_session=False) if ids else 0
    db.session.commit()
    return n


def announce_certificates(now=None):
    """Tell the students of a batch that ended in the last two weeks that their certificate is ready, once each.
    Most of them finish the last task before the end date, so finishing a task cannot be the only trigger."""
    from flask import url_for
    from ..models import Batch, Enrollment, Notification, PAID_ENROLLMENT, User
    from ..services import course_certificate, notify
    now = now or utcnow()
    today = local_day(now)
    sent = 0
    for b in Batch.query.filter(Batch.end_date <= today, Batch.end_date > today - timedelta(days=14)):
        if b.program.is_free:
            continue
        ended = datetime.combine(b.end_date, time()) - LOCAL_OFFSET
        link = url_for("courses.certificate", slug=b.program.slug)
        for e in Enrollment.query.filter(Enrollment.batch_id == b.id, Enrollment.status.in_(PAID_ENROLLMENT)):
            told = Notification.query.filter(
                Notification.user_id == e.user_id, Notification.message_key == "notif.certificate_ready",
                Notification.link == link, Notification.created_at >= ended).first()
            if told or not state(e.user_id, b.program, now)["finished"]:
                continue
            # locked so that two workers never tell her twice
            user = User.query.filter_by(id=e.user_id).with_for_update().first()
            cert = course_certificate(user, b.program)
            if (cert is None or issued_early(cert)) and not Notification.query.filter(
                    Notification.user_id == user.id, Notification.message_key == "notif.certificate_ready",
                    Notification.link == link, Notification.created_at >= ended).first():
                notify(user.id, "notif.certificate_ready", link, program=b.program.name_en, program_ar=b.program.name_ar)
                sent += 1
            db.session.commit()
    return sent
