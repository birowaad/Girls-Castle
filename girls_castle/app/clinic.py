"""Tower 1 clinic: specialist grammar and pronunciation sessions built on what students flag during the week.

So no course student feels left alone with a problem:

1. She writes her problem (grammar or pronunciation) at My Castle -> Clinic, and sees its status there.
2. The course team gets it at once in the «courses» topic of the team group, and the trainer sees it on
   Admin -> Clinic, grouped by skill and batch. A problem still waiting after STALE_DAYS days is marked red.
3. The trainer schedules a short clinic session for the batch (a batch Session with kind clinic_grammar or
   clinic_pronunciation) and ticks the problems it covers: those students get a notification (and a Telegram
   message if they linked the bot). The session is open to the whole batch, uses the usual Meet link and
   attendance, so its minutes count in her achievement hours like any live lesson.
4. Small problems can be answered with a written note instead. When the clinic session has ended, its
   problems are closed automatically.

Members in their free month use the clinic too (Abeer, 2026-12-23: the clinics are part of the free month). Their
problems have no batch, so every trainer sees them. The trainer answers in writing, or ticks them when booking a
session of any batch: those members come as guests and see only the sessions they are booked in. A session with
guests needs its own meeting link, so a course's permanent link never reaches someone outside the course.
"""
from datetime import date, timedelta

from flask import url_for

from .extensions import db
from .models import Batch, Enrollment, Session, SkillRequest, CLINIC_KINDS, SKILL_REQUEST_SKILLS, PAID_ENROLLMENT
from .models.base import utcnow
from .free_month import has_month
from .services import notify

STALE_DAYS = 5
BODY_MIN, BODY_MAX = 10, 800
OPEN_LIMIT = 3                 # open problems per student at a time (keeps the list readable for the trainer)
CLINIC_MINUTES = 25            # default length, like the free practice sessions
SKILL_OF = {v: k for k, v in CLINIC_KINDS.items()}


def paid_batches(user, today=None):
    """Her batches with a confirmed seat that have not ended yet (the clinic is part of the paid course)."""
    today = today or date.today()
    rows = (Batch.query.join(Enrollment, Enrollment.batch_id == Batch.id)
            .filter(Enrollment.user_id == user.id, Enrollment.status.in_(PAID_ENROLLMENT),
                    Batch.status.in_(("open", "running")), Batch.end_date >= today)
            .order_by(Batch.start_date).all())
    return rows


def can_ask(user, batches=None):
    """A confirmed seat in a running course, or a free month that has not ended."""
    if batches is None:
        batches = paid_batches(user)
    return bool(batches) or (has_month(user) and user.membership_until > utcnow())


def close_finished(now=None):
    """Problems planned for a clinic session that has ended are done."""
    now = now or utcnow()
    changed = 0
    for r in (SkillRequest.query.join(Session, Session.id == SkillRequest.session_id)
              .filter(SkillRequest.status == "planned").all()):
        if r.session.starts_at + timedelta(minutes=r.session.duration_minutes or CLINIC_MINUTES) <= now:
            r.status, r.done_at = "done", now
            changed += 1
    if changed:
        db.session.commit()
    return changed


def upcoming_clinics(batch_ids, now=None, user=None):
    """The clinic sessions of these batches, and with a user also the ones her own problems are booked in."""
    now = now or utcnow()
    mine = Session.batch_id.in_(batch_ids or [0])
    if user is not None:
        mine = db.or_(mine, Session.id.in_(db.session.query(SkillRequest.session_id).filter(
            SkillRequest.user_id == user.id, SkillRequest.session_id.isnot(None))))
    return (Session.query.filter(mine, Session.kind.in_(tuple(CLINIC_KINDS.values())),
                                 Session.starts_at >= now - timedelta(minutes=CLINIC_MINUTES))
            .order_by(Session.starts_at).all())


def submit(user, skill, body, batch):
    """Save her problem and tell the course team. Returns (request, error_key)."""
    body = (body or "").strip()
    if skill not in SKILL_REQUEST_SKILLS:
        return None, "clinic.err_skill"
    if not BODY_MIN <= len(body) <= BODY_MAX:
        return None, "clinic.err_body"
    if SkillRequest.query.filter_by(user_id=user.id, status="open").count() >= OPEN_LIMIT:
        return None, "clinic.err_limit"
    req = SkillRequest(user_id=user.id, batch_id=batch.id if batch else None, skill=skill, body=body)
    db.session.add(req)
    db.session.commit()
    _alert_team(req)
    return req, None


def _alert_team(req):
    try:
        from .telegram import team
        skill = "القواعد" if req.skill == "grammar" else "النطق"
        where = f" · {req.batch.program.name_ar} ({req.batch.name})" if req.batch else " · عضوة في الشهر المجاني"
        handle = (f" @{req.user.profile.telegram_username}"
                  if req.user.profile and req.user.profile.telegram_username else "")
        team.alert("courses", f"🩺 مشكلة جديدة في {skill} من {req.user.full_name}{handle}{where}:\n"
                              f"«{req.body[:500]}»\n\nتظهر في لوحة الإدارة ← عيادة القواعد والنطق")
    except Exception:          # the team group is optional
        db.session.rollback()


def trainer_view(batches, now=None):
    """Open problems of these batches and of free-month members (no batch: any trainer), grouped by skill."""
    now = now or utcnow()
    ids = [b.id for b in batches]
    seen = db.or_(SkillRequest.batch_id.in_(ids or [0]), SkillRequest.batch_id.is_(None))
    rows = SkillRequest.query.filter(SkillRequest.status == "open", seen).order_by(SkillRequest.created_at).all()
    groups = {s: [r for r in rows if r.skill == s] for s in SKILL_REQUEST_SKILLS}
    stale = sum(1 for r in rows if r.age_days(now) >= STALE_DAYS)
    planned = (SkillRequest.query.filter(SkillRequest.status == "planned", seen)
               .order_by(SkillRequest.created_at).all())
    return {"groups": groups, "stale": stale, "open": len(rows), "planned": planned}


def needs_own_link(batch, request_ids, meeting_url):
    """True when free-month members are ticked but the session would use the course's own permanent link."""
    if meeting_url and meeting_url != batch.meeting_url:
        return False
    return bool(request_ids) and SkillRequest.query.filter(
        SkillRequest.id.in_(request_ids), SkillRequest.batch_id.is_(None), SkillRequest.status == "open").count() > 0


def schedule(batch, skill, starts_at, minutes, meeting_url, title, request_ids, by_user):
    """Create the clinic session and attach the chosen problems: this batch's and free-month members'.
    Returns (session, number of problems)."""
    sess = Session(batch_id=batch.id, kind=CLINIC_KINDS[skill], title=title[:160], starts_at=starts_at,
                   duration_minutes=minutes, meeting_url=meeting_url or batch.meeting_url)
    db.session.add(sess)
    db.session.flush()
    reqs = (SkillRequest.query.filter(SkillRequest.id.in_(request_ids or [0]),
                                      db.or_(SkillRequest.batch_id == batch.id, SkillRequest.batch_id.is_(None)),
                                      SkillRequest.status == "open").all())
    when = starts_at.strftime("%Y-%m-%d %H:%M")
    for r in reqs:
        r.status, r.session_id, r.handled_by_id = "planned", sess.id, by_user.id
        notify(r.user_id, "notif.clinic_planned", url_for("member.clinic"), title=sess.title, date=when)
    db.session.commit()
    _tell_students(reqs, sess, when)
    return sess, len(reqs)


def _tell_students(reqs, sess, when):
    from .telegram import bot
    if not bot.enabled():
        return
    link = bot.site_url() + url_for("member.clinic")
    for r in reqs:
        pr = r.user.profile
        if not (pr and pr.telegram_chat_id and pr.telegram_reminders):
            continue
        ar = (r.user.preferred_language or "ar") == "ar"
        text = (f"🩺 مشكلتك وصلت للمدربة المتخصصة 🤍\nحجزنا ليكي جلسة «{sess.title}» يوم {when} "
                f"({sess.duration_minutes} دقيقة)، والمدربة بتشتغل فيها على مشكلتك.\nمستنينك!"
                if ar else
                f"🩺 Your question reached the specialist trainer 🤍\nWe booked «{sess.title}» on {when} "
                f"({sess.duration_minutes} min) and she will work on it there. See you!")
        try:
            bot.send(pr.telegram_chat_id, text, ("العيادة 🩺" if ar else "Clinic 🩺", link))
        except Exception:
            pass


def answer(req, note, by_user):
    """A written answer from the trainer closes the problem."""
    req.trainer_note, req.status, req.done_at, req.handled_by_id = (note or "").strip()[:2000], "done", utcnow(), by_user.id
    notify(req.user_id, "notif.clinic_answered", url_for("member.clinic"))
    db.session.commit()
