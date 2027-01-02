"""Who may send the end-of-course survey, saving it, and telling the right people.

She may send it for a batch of a paid course when her seat is confirmed and she finished the course:
    - the team marked her seat "completed", or
    - the batch is over (courses/completion.py) and she holds its certificate or did at least `min_done` % of the
      lessons (admin setting; a course without lessons on the platform only needs the batch to be over), or
    - an admin wrote an "early" exception for her (CourseFeedbackGrant, with the reason).
Apart from it, an admin can open the short "week" survey about the platform for a whole running batch (open_week). It is
sent once, closes when the batch ends, and changes nothing in the end-of-course survey or its numbers.
One survey per batch. An "again" exception allows one more; the newest one is the one that counts.
"""
import json
from datetime import datetime, time, timedelta

from flask import url_for
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from ..extensions import db
from ..models import (Batch, Certificate, CourseFeedback, CourseFeedbackAlert, CourseFeedbackAnswer, CourseFeedbackGrant,
                      CourseModule, Enrollment, Lesson, LessonProgress, Notification, Role, User, PAID_ENROLLMENT)
from ..models.base import utcnow
from ..services import notify
from . import stats
from .questions import FORM_VERSION, final, from_rows, to_rows

INVITE_DAYS = 14        # a batch that ended longer ago is not invited any more (the survey itself stays open)


# ------------------------------------------------------------------ who may send it
def finished_ids(batch, min_done=None, now=None):
    """Ids of this batch's students who finished the course, by the rule above without the exceptions."""
    from ..courses.completion import _over
    if batch.program.is_free or batch.status == "cancelled":
        return set()
    seats = [e for e in batch.enrollments if e.status in PAID_ENROLLMENT]
    done = {e.user_id for e in seats if e.status == "completed"}
    rest = {e.user_id for e in seats} - done
    if not rest or not _over(batch, now or utcnow()):
        return done
    # the same lessons the certificate counts: one nobody gave a date is left out, the batch ended without it
    lessons = [ls.id for ls in Lesson.query.join(CourseModule).filter(CourseModule.program_id == batch.program_id)
               if ls.week_no or not ls.is_held()]
    if not lessons:
        return done | rest
    min_done = stats.settings()["min_done"] if min_done is None else min_done
    counts = dict(db.session.query(LessonProgress.user_id, db.func.count(LessonProgress.id)).filter(
        LessonProgress.status == "completed", LessonProgress.lesson_id.in_(lessons),
        LessonProgress.user_id.in_(rest)).group_by(LessonProgress.user_id).all())
    certified = {c.user_id for c in Certificate.query.filter(Certificate.user_id.in_(rest), Certificate.revoked.is_(False),
                 (Certificate.batch_id == batch.id) | (Certificate.batch_id.is_(None) & (Certificate.program_id == batch.program_id)
                                                       & (Certificate.created_at >= datetime.combine(batch.start_date, time()))))}
    return done | {u for u in rest if u in certified or 100 * counts.get(u, 0) >= min_done * len(lessons)}


def _grants(batch, kind):
    return [g.user_id for g in CourseFeedbackGrant.query.filter_by(batch_id=batch.id, kind=kind)]


def eligible_ids(batch, min_done=None, now=None):
    """Everyone who may send it, the early exceptions included. Always students with a confirmed seat."""
    seats = {e.user_id for e in batch.enrollments if e.status in PAID_ENROLLMENT}
    if batch.program.is_free or batch.status == "cancelled":
        return set()
    return finished_ids(batch, min_done, now) | (seats & set(_grants(batch, "early")))


def sent(user_id, batch_id, form="end"):
    return (CourseFeedback.query.filter_by(user_id=user_id, batch_id=batch_id, status="submitted", form=form)
            .order_by(CourseFeedback.attempt.desc()).all())


def state(user, batch, now=None):
    """"open" she may send it now | "sent" she already did | "early" the course is not finished for her | None: not hers."""
    if batch.program.is_free or not any(e.user_id == user.id and e.status in PAID_ENROLLMENT for e in batch.enrollments):
        return None
    done = sent(user.id, batch.id)
    if done:
        return "open" if len(done) <= _grants(batch, "again").count(user.id) else "sent"
    return "open" if user.id in eligible_ids(batch, now=now) else "early"


def running(batch, now=None):
    from ..courses.completion import _over
    return not batch.program.is_free and batch.status != "cancelled" and not _over(batch, now or utcnow())


def week_missing(batch):
    """Confirmed students of a running batch for whom the week survey is not open yet."""
    if not running(batch):
        return set()
    return {e.user_id for e in batch.enrollments if e.status in PAID_ENROLLMENT} - set(_grants(batch, "week"))


def open_week(batch, reason, admin_id):
    """Open the week survey for every student it is not open for. Returns how many. The line in their course
    card is there at once; the notification and the Telegram message come from invite_finished within the hour."""
    ids = sorted(week_missing(batch))
    for uid in ids:
        db.session.add(CourseFeedbackGrant(user_id=uid, batch_id=batch.id, kind="week", reason=reason, granted_by_id=admin_id))
    return len(ids)


def week_state(user, batch, now=None):
    """"open" | "sent" | None: it was not opened for her, or the batch is over."""
    if not any(e.user_id == user.id and e.status in PAID_ENROLLMENT for e in batch.enrollments):
        return None
    if sent(user.id, batch.id, "week"):
        return "sent"
    return "open" if running(batch, now) and user.id in _grants(batch, "week") else None


def open_weeks(user, now=None):
    return [e.batch for e in user.enrollments if e.status in PAID_ENROLLMENT and week_state(user, e.batch, now) == "open"]


def open_batches(user, now=None):
    """Her batches whose survey is waiting for her, newest first (the card on her home page)."""
    seats = [e.batch for e in user.enrollments if e.status in PAID_ENROLLMENT and not e.batch.program.is_free]
    return sorted((b for b in seats if state(user, b, now) == "open"), key=lambda b: b.end_date, reverse=True)


# ------------------------------------------------------------------ saving
def draft_of(user, batch, create=False, form="end"):
    """Her unsent survey for this batch. With create, a new one numbered after those she already sent."""
    mine = CourseFeedback.query.filter_by(user_id=user.id, batch_id=batch.id)
    row = mine.filter_by(status="draft", form=form).first()
    if row is None and create:
        last = mine.order_by(CourseFeedback.attempt.desc()).first()
        row = CourseFeedback(user_id=user.id, batch_id=batch.id, attempt=(last.attempt if last else 0) + 1, form=form, form_version=FORM_VERSION)
        db.session.add(row)
        try:
            db.session.commit()
        except IntegrityError:          # the same form saved twice at once: the other request made it
            db.session.rollback()
            row = mine.filter_by(status="draft", form=form).first()
    return row


def draft_data(row):
    try:
        return json.loads(row.draft) if row and row.draft else {}
    except ValueError:
        return {}


def save_draft(user, batch, data, form="end"):
    """False when there is nothing to save into any more (the survey was sent from another tab)."""
    row = draft_of(user, batch, create=True, form=form)
    if row is None:
        return False
    # only while it is still a draft: a late automatic save never reopens a sent survey
    n = CourseFeedback.query.filter_by(id=row.id, status="draft").update(
        {"draft": json.dumps(data, ensure_ascii=False), "updated_at": utcnow()}, synchronize_session=False)
    db.session.commit()
    return bool(n)


def submit(user, batch, data, form="end"):
    """Send a checked survey. Returns it, or None when it was already sent (a double tap, another tab)."""
    row = draft_of(user, batch, create=True, form=form)
    now = utcnow()
    # one request wins the change draft -> submitted
    if row is None or not CourseFeedback.query.filter_by(id=row.id, status="draft").update(
            {"status": "submitted", "submitted_at": now, "draft": None, "form_version": FORM_VERSION, "updated_at": now},
            synchronize_session=False):
        db.session.rollback()
        return None
    db.session.expire(row)          # the update above went past the session
    for question, option, number, text in to_rows(final(data)):
        db.session.add(CourseFeedbackAnswer(feedback_id=row.id, question=question, option=option, number=number, text=text))
    notify(user.id, "notif.cfb_received", url_for("member.course_feedback_thanks", batch_id=batch.id, form=None if form == "end" else form),
           program=batch.program.name_en, program_ar=batch.program.name_ar)
    db.session.flush()
    if form == "week":
        _tell_week(batch, data)
    else:
        _tell_team(batch)
    db.session.commit()
    return row


def responses(batch_ids, form="end"):
    """The surveys that count: the newest sent one of each student for each batch, newest first."""
    rows = (CourseFeedback.query.options(selectinload(CourseFeedback.answers))
            .filter(CourseFeedback.status == "submitted", CourseFeedback.form == form, CourseFeedback.batch_id.in_(list(batch_ids) or [0]))
            .order_by(CourseFeedback.attempt.desc()).all())
    newest = {}
    for r in rows:
        newest.setdefault((r.user_id, r.batch_id), r)
    return sorted(newest.values(), key=lambda r: (r.submitted_at, r.id), reverse=True)


# ------------------------------------------------------------------ notifications
def admins():
    return [u.id for u in User.query.join(Role).filter(Role.name.in_(("super_admin", "admin")), User.is_active_account.is_(True))]


def trainer_id(batch):
    return batch.instructor.user_id if batch.instructor else None


def notify_once(user_id, key, link, batch):
    """Not again while the same notification still waits unread, so ten surveys in one evening are one line."""
    if user_id is None or Notification.query.filter_by(user_id=user_id, message_key=key, link=link, is_read=False).first():
        return
    notify(user_id, key, link, program=batch.program.name_en, program_ar=batch.program.name_ar, batch=batch.name)


def _tell_team(batch):
    """After a survey came in: the trainer hears of new answers; she and the admins hear of each alert once per batch."""
    link = url_for("admin.course_feedback", batch=batch.id)
    notify_once(trainer_id(batch), "notif.cfb_new", link, batch)
    cfg = stats.settings()
    s = stats.summarise([from_rows(r.answers) for r in responses([batch.id])])
    known = {a.code for a in CourseFeedbackAlert.query.filter_by(batch_id=batch.id)}
    fresh = [a for a in stats.alerts(s, cfg) if a["code"] not in known]
    told = False
    for a in fresh:
        try:
            with db.session.begin_nested():
                db.session.add(CourseFeedbackAlert(batch_id=batch.id, code=a["code"]))
            told = True
        except IntegrityError:      # another survey sent at the same moment announced it
            pass
    if told:
        for uid in {trainer_id(batch), *admins()}:
            notify_once(uid, "notif.cfb_alert", link + "#alerts", batch)


def _tell_week(batch, data):
    """The trainer hears of new answers; she and the admins hear when a student is stuck and asks for help."""
    link = url_for("admin.course_feedback_week", batch=batch.id)
    notify_once(trainer_id(batch), "notif.cfb_week_new", link, batch)
    if data.get("w_contact") == "yes" or data.get("w_helped") == "no":
        for uid in {trainer_id(batch), *admins()}:
            notify_once(uid, "notif.cfb_week_help", link + "#help", batch)


TELEGRAM = {
    "ar": ("🌸 وصلتِ لنهاية {program}، مبروك!\n\nدايرين نسمع رأيك في الكورس: شنو فادك وشنو نطوّرو. الاستبيان بياخد 5–7 دقائق، "
           "وإجاباتك ما بتظهر للعضوات أو الزائرات.", "ابدئي الاستبيان"),
    "en": ("🌸 You reached the end of {program}, well done!\n\nTell us what helped you and what we should improve. It takes "
           "5–7 minutes, and your answers are never shown to members or visitors.", "Start the survey"),
    "ar_week": ("🌸 كيف ماشة معاك المنصة في {program}؟\n\nاستبيان قصير (3–4 دقائق) عن سهولة المنصة والتعوّد عليها، "
                "عشان نحل أي مشكلة بتأخرك بدري. إجاباتك ما بتظهر للعضوات أو الزائرات.", "ابدئي الاستبيان"),
    "en_week": ("🌸 How is the platform working for you in {program}?\n\nA short survey (3–4 minutes) about how easy it is "
                "and getting used to it, so we can fix anything that slows you down. Your answers are never shown to members or "
                "visitors.", "Start the survey"),
}


def invite_finished(now=None):
    """Invite each student once when her batch has ended and she finished the course, and once when an admin opened the
    week survey for her batch: a notification in the castle, and one Telegram message when she linked the bot. Runs about
    hourly in the background; no reminders after it."""
    from ..courses.tasks import local_day
    now = now or utcnow()
    today = local_day(now)
    n = 0
    for b in Batch.query.filter(Batch.end_date > today - timedelta(days=INVITE_DAYS),
                                (Batch.end_date <= today) | (Batch.status == "completed")).all():
        if not b.program.is_free and b.status != "cancelled":
            n += _invite(b, finished_ids(b, now=now), "end", now)
    opened = {}
    for g in CourseFeedbackGrant.query.filter(CourseFeedbackGrant.kind == "week", CourseFeedbackGrant.created_at > now - timedelta(days=INVITE_DAYS)):
        opened.setdefault(g.batch_id, set()).add(g.user_id)
    for batch_id, ids in opened.items():
        b = db.session.get(Batch, batch_id)
        if running(b, now):
            n += _invite(b, ids & {e.user_id for e in b.enrollments if e.status in PAID_ENROLLMENT}, "week", now)
    return n


def _invite(b, ids, form, now):
    import html
    from ..telegram import absence, bot
    from ..telegram.task_nudges import WAKING, offset_of
    key = "notif.cfb_week" if form == "week" else "notif.cfb_invite"
    link = url_for("member.week_survey" if form == "week" else "member.course_feedback", batch_id=b.id)
    n = 0
    told = {u for (u,) in db.session.query(Notification.user_id).filter_by(message_key=key, link=link)}
    answered = {u for (u,) in db.session.query(CourseFeedback.user_id).filter_by(batch_id=b.id, status="submitted", form=form)}
    for uid in sorted(ids - told - answered):
        user = User.query.filter_by(id=uid).with_for_update().first()       # two workers never invite her twice
        pr = user.profile
        awake = WAKING[0] <= (now + timedelta(minutes=offset_of(pr))).hour < WAKING[1] if pr else True
        if not user.is_active_account or not awake or Notification.query.filter_by(user_id=uid, message_key=key, link=link).first():
            db.session.commit()
            continue
        notify(uid, key, link, program=b.program.name_en, program_ar=b.program.name_ar)
        db.session.commit()
        n += 1
        if bot.enabled() and pr and pr.telegram_chat_id and pr.telegram_reminders:
            lang = absence.lang_of(user)
            text, button = TELEGRAM[lang if form == "end" else lang + "_week"]
            bot.deliver(pr.telegram_chat_id, text.format(program=html.escape(b.program.t("name", lang))), (button, bot.site_url() + link))
    return n
