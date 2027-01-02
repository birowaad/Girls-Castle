"""Session reminders: 24 hours, 1 hour and 30 minutes before every event a member booked, or that is for her batch.
Sent by Telegram (if she linked the bot) and always as an in-platform notification."""
import html
import threading
import time
from datetime import timedelta

from flask import current_app, url_for
from sqlalchemy.exc import IntegrityError

from ..events.audience import recipient_ids
from ..events.exclusive import locked_for
from ..events.timing import SUDAN_OFFSET, saved_offset, to_local, when_text
from ..extensions import db
from ..models import Event, ReminderLog, User
from ..models.base import utcnow
from ..services import notify
from . import bot

WINDOWS = (("24h", timedelta(hours=24), timedelta(hours=2)),   # send between 24h and 2h before
           ("1h", timedelta(hours=1), timedelta(minutes=30)),    # between 1 hour and 30 minutes before
           ("30m", timedelta(minutes=30), timedelta(0)))        # send in the last 30 minutes

TEXT = {
    "ar": {"24h": "⏰ تذكير من القلعة\nجلستك «{title}» {day}\n🗓 {when}",
           "1h": "⏳ جلستك «{title}» تبدأ خلال ساعة\n🗓 {when}\nنلقاك هناك 🌸",
           "30m": "🔔 جلستك «{title}» تبدأ بعد أقل من 30 دقيقة!\nجهّزي سماعتك وادخلي من الزر بالأسفل 🌸",
           "btn": {"24h": "تفاصيل الفعالية", "1h": "تفاصيل الفعالية", "30m": "ادخلي الجلسة"}},
    "en": {"24h": "⏰ Girls' Castle reminder\nYour session “{title}” is {day}\n🗓 {when}",
           "1h": "⏳ Your session “{title}” starts within the hour\n🗓 {when}\nSee you there 🌸",
           "30m": "🔔 Your session “{title}” starts in less than 30 minutes!\nGrab your headphones and join below 🌸",
           "btn": {"24h": "Event details", "1h": "Event details", "30m": "Join the session"}},
}


DAY = {"ar": {True: "اليوم", False: "غدًا"}, "en": {True: "today", False: "tomorrow"}}


def _is_today(ev, now, offset=None):
    """The first reminder can also go out late (booked or linked a few hours before), so say which day it really is
    for her (in Sudan when her zone is not known)."""
    offset = SUDAN_OFFSET if offset is None else offset
    return to_local(ev.starts_at, offset).date() == to_local(now, offset).date()


def run_due_reminders(now=None):
    """Send every reminder that is due. Safe to run from several workers at once."""
    now = now or utcnow()
    sent = 0
    events = (Event.query.filter(Event.is_published.is_(True), Event.starts_at > now,
                                 Event.starts_at <= now + timedelta(hours=24)).all())
    for ev in events:
        for kind, before, until in WINDOWS:
            if not (ev.starts_at - before <= now < ev.starts_at - until):
                continue
            sent_to = {uid for (uid,) in db.session.query(ReminderLog.user_id).filter_by(event_id=ev.id, kind=kind)}
            for uid in sorted(recipient_ids(ev) - sent_to):
                if locked_for(ev, db.session.get(User, uid)):
                    continue   # she booked before it became a paid-course session
                log = ReminderLog(event_id=ev.id, user_id=uid, kind=kind)
                db.session.add(log)
                try:
                    db.session.commit()  # claim it first: the unique key stops duplicates
                except IntegrityError:
                    db.session.rollback()
                    continue
                user = db.session.get(User, uid)
                zone = saved_offset(user)
                today = _is_today(ev, now, zone)
                link = bot.site_url() + (url_for("practice.room", room_id=ev.room_id) if ev.room_id and kind == "30m"
                                         else url_for("events.detail", event_id=ev.id))
                # she may read it days later, so the texts of these keys give the date and never "today" / "tomorrow"
                key = kind if kind != "24h" else "today" if today else "tomorrow"
                notify(user.id, "notif.reminder_" + key, link, title=ev.title,
                       when=when_text(ev.starts_at, "en", zone), when_ar=when_text(ev.starts_at, "ar", zone))
                pr = user.profile
                if bot.enabled() and pr and pr.telegram_chat_id and pr.telegram_reminders:
                    lang = "ar" if (user.preferred_language or "ar") == "ar" else "en"
                    msg = TEXT[lang][kind].format(title=html.escape(ev.title), day=DAY[lang][today],
                                                  when=when_text(ev.starts_at, lang, zone))
                    log.telegram_ok = bot.deliver(pr.telegram_chat_id, msg, (TEXT[lang]["btn"][kind], link)) == bot.SENT
                db.session.commit()
                sent += 1
    return sent


def announce_released_lessons(now=None):
    """Tell enrolled members when a scheduled lesson opens (in-platform notification). Runs with the reminders."""
    from ..models import Lesson
    from ..services import notify_batch
    now = now or utcnow()
    due = Lesson.query.filter(Lesson.release_notified.is_(False), Lesson.publish_at.isnot(None),
                              Lesson.publish_at <= now).all()
    for ls in due:
        claimed = (Lesson.query.filter(Lesson.id == ls.id, Lesson.release_notified.is_(False))
                   .update({"release_notified": True}, synchronize_session=False))
        db.session.commit()            # claim first so two workers never announce twice
        if not claimed:
            continue
        program = ls.module.program
        for b in program.batches:
            notify_batch(b, "notif.new_lesson", url_for("courses.course", slug=program.slug),
                         title=ls.title_en, title_ar=ls.title_ar)
        db.session.commit()
    return len(due)


def start_background_loop(app, every=60):
    """Runs inside each web worker. Reminders only go out while the service is awake (always on the paid
    plan; on the free plan the "Uptime check" GitHub workflow keeps it awake)."""
    def loop():
        hooked = False
        rounds = 0
        time.sleep(20)   # let the worker finish starting before the first round
        while True:
            try:
                with app.app_context():
                    site = bot.site_url() or "http://localhost"
                with app.test_request_context(base_url=site):
                    if not hooked and bot.enabled():
                        hooked = bot.set_webhook()
                    rounds += 1
                    if rounds % 60 == 1:  # about hourly: keep a week of daily template events ahead
                        try:
                            from ..events.generate import generate
                            generate(7)
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Event templates error: %s", str(exc)[:300])
                        try:  # course voice recordings 30 days after the batch ended
                            from ..courses.recording import purge_old
                            purge_old()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Recording clean-up error: %s", str(exc)[:300])
                        try:  # speaking tests taken without an account, 7 days on
                            from ..placement.guest import purge_old as purge_guest_tests
                            purge_guest_tests()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Guest tests clean-up error: %s", str(exc)[:300])
                        try:  # files attached to ordinary rooms, 30 days on
                            from ..practice.files import purge_old as purge_room_files
                            purge_room_files()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Room files clean-up error: %s", str(exc)[:300])
                        try:  # this week's and next week's challenge drafts from the fixed schedule
                            from ..challenge_schedule import ensure_upcoming
                            ensure_upcoming()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Challenge schedule error: %s", str(exc)[:300])
                    run_due_reminders()
                    announce_released_lessons()
                    try:  # the messages around the level test: her level and plan a minute after it
                        from .level_plan import run_level_plans
                        run_level_plans()
                    except Exception as exc:
                        db.session.rollback()
                        app.logger.warning("Level plan messages error: %s", str(exc)[:300])
                    try:  # invitations to an event from a partner or a friend
                        from .event_invites import run_event_invites
                        run_event_invites()
                    except Exception as exc:
                        db.session.rollback()
                        app.logger.warning("Event invitations error: %s", str(exc)[:300])
                    if rounds % 60 == 2:  # about hourly: batches that ended, certificates ready
                        try:
                            from ..courses.completion import announce_certificates, delete_early_notifications
                            removed = delete_early_notifications()
                            if removed:
                                app.logger.info("Early certificate notifications deleted: %s", removed)
                            announce_certificates()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Certificate notice error: %s", str(exc)[:300])
                        try:  # their students are asked for their opinion of the course, once
                            from ..feedback.service import invite_finished
                            invite_finished()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Course feedback invitation error: %s", str(exc)[:300])
                    from ..courses import summary_score      # first marks for new summaries, in a thread of their own
                    summary_score.kick(app)
                    if rounds % 10 == 1:  # every ~10 minutes: absence follow-up (ladder only in the evening)
                        try:  # partner calls and live sessions done by talk time / attendance
                            from ..courses.partners import sweep
                            sweep()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Partner/live sweep error: %s", str(exc)[:300])
                        try:  # committed members' next free month
                            from ..free_month import run_renewals
                            run_renewals()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Free month renewal error: %s", str(exc)[:300])
                        try:
                            from .absence import run_absence_nudges, welcome_back
                            run_absence_nudges()
                            welcome_back()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Absence follow-up error: %s", str(exc)[:300])
                        try:  # after the absence round, which counts towards the same daily limit
                            from .task_nudges import run_task_nudges
                            run_task_nudges()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Task reminders error: %s", str(exc)[:300])
                        try:  # a new member's first three weeks
                            from .signup_nudges import run_signup_nudges
                            run_signup_nudges()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Sign-up messages error: %s", str(exc)[:300])
                        try:  # last: these give way to every other message of the day
                            from .streak_nudges import run_streak_nudges
                            run_streak_nudges()
                        except Exception as exc:
                            db.session.rollback()
                            app.logger.warning("Streak messages error: %s", str(exc)[:300])
            except Exception as exc:  # keep the loop alive whatever happens
                app.logger.warning("Reminder loop error: %s: %s", type(exc).__name__, str(exc)[:300])
                try:
                    with app.app_context():
                        db.session.rollback()
                except Exception:
                    pass
            time.sleep(every)
    t = threading.Thread(target=loop, name="reminders", daemon=True)
    t.start()
    return t
