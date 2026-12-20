"""Admin side of the fixed weekly challenge schedule (Tower 2, Way to Speak): see app/challenge_schedule.py.

On /admin/challenges the admin
- edits the fixed schedule (day, Makkah time, length, skill and trainer of each slot),
- sees this week and the next ones as a grid (what is ready, what has no video yet),
- fills a week's drafts from the schedule (also done automatically for this week and next week),
- then "publishes and announces" a week: the drafts go live, each day's live session is added to the events
  calendar, members get an announcement on the community page with a notification, and a ready-to-copy
  Arabic text is shown for Telegram / WhatsApp. Nothing here posts outside the platform.
"""
from datetime import date, datetime, timedelta

from flask import request, redirect, url_for, flash, current_app
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import DiscussionTopic, Event, EventRSVP, PracticeRoom, User
from ..services import notify
from ..challenge_schedule import (DAYS_AR, DAYS_EN, MAX_SLOTS, SCHEDULE_OFFSET, SLOT_SKILLS, auto_enabled, fill_week,
                                  load_slots, save_slots, slot_for, sync_drafts, time_label, week_challenges, week_start, _clean_time)
from .challenge_routes import ALL_STAFF, _trainers
from .routes import bp, _confirm

PLAN_WEEKS = 4                 # weeks shown in the admin grid (this week + 3)
ICONS = {"pronunciation": "🗣️", "shadowing": "🎧", "grammar": "📘", "vocabulary": "📝"}


def week_plan(today=None):
    """This week and the next ones, each with its challenges and the schedule slots still missing."""
    slots = load_slots()
    first = week_start(today or date.today())
    weeks = []
    for i in range(PLAN_WEEKS):
        sunday = first + timedelta(weeks=i)
        rows = week_challenges(sunday)
        have = {(c.skill, c.starts_on) for c in rows}
        missing = [s for s in slots if (s["skill"], sunday + timedelta(days=s["day"])) not in have]
        weeks.append(dict(start=sunday, end=sunday + timedelta(days=6), rows=rows, missing=missing,
                          slot={c.id: slot_for(c, slots) for c in rows},
                          drafts=sum(1 for c in rows if not c.is_published),
                          no_video=sum(1 for c in rows if not c.video_url),
                          announced=_announcement(sunday) is not None,
                          text=announcement_text(sunday, rows, slots) if rows else ""))
    return weeks


def schedule_context():
    return dict(slots=load_slots(), auto=auto_enabled(), max_slots=MAX_SLOTS, slot_skills=SLOT_SKILLS,
                days_ar=DAYS_AR, days_en=DAYS_EN, time_label=time_label)


@bp.route("/challenges/schedule", methods=["POST"])
@role_required(*ALL_STAFF)
def challenge_schedule_save():
    """Save the fixed weekly schedule (rows with no skill are removed)."""
    _confirm()
    f = request.form
    staff = {u.id for u in _trainers()}
    slots = []
    for i in range(MAX_SLOTS):
        skill = f.get(f"skill_{i}")
        hhmm = _clean_time(f.get(f"time_{i}"))
        day = f.get(f"day_{i}", type=int)
        if skill not in SLOT_SKILLS or hhmm is None or day is None or not 0 <= day <= 6:
            continue
        trainer = f.get(f"trainer_{i}", type=int)
        slots.append(dict(skill=skill, day=day, time=hhmm,
                          minutes=min(max(f.get(f"minutes_{i}", type=int) or 30, 15), 120),
                          trainer_id=trainer if trainer in staff else None))
    if not slots:
        flash(t("chw.empty_schedule"), "error")
        return redirect(url_for("admin.challenges") + "#schedule")
    slots.sort(key=lambda s: (s["day"], s["time"]))
    save_slots(slots, auto=bool(f.get("auto")))
    sync_drafts(slots)
    db.session.commit()
    flash(t("chw.schedule_saved"), "success")
    return redirect(url_for("admin.challenges") + "#schedule")


@bp.route("/challenges/week", methods=["POST"])
@role_required(*ALL_STAFF)
def challenge_week_prepare():
    """Add the week's missing challenges as drafts, following the fixed schedule."""
    _confirm()
    sunday = _sunday(request.form.get("week"))
    if not sunday:
        flash(t("chw.bad_week"), "error")
        return redirect(url_for("admin.challenges") + "#week-plan")
    added = fill_week(sunday, created_by_id=current_user.id)
    db.session.commit()
    flash(t("chw.prepared", n=added), "success" if added else "info")
    return redirect(url_for("admin.challenges") + f"#week-{sunday.isoformat()}")


@bp.route("/challenges/week/announce", methods=["POST"])
@role_required(*ALL_STAFF)
def challenge_week_announce():
    """Publish a week's challenges, add each day's live session to the events calendar (optional) and post
    one announcement on the community page with a notification to every member."""
    _confirm()
    sunday = _sunday(request.form.get("week"))
    rows = week_challenges(sunday) if sunday else []
    if not rows:
        flash(t("chw.nothing"), "error")
        return redirect(url_for("admin.challenges") + "#week-plan")
    slots = load_slots()
    sessions = 0
    for c in rows:
        c.is_published = True
        slot = slot_for(c, slots)
        if request.form.get("sessions") and slot:
            local = datetime.combine(c.starts_on, datetime.strptime(slot["time"], "%H:%M").time())
            _live_event(c, local - timedelta(minutes=SCHEDULE_OFFSET), slot["minutes"])
            sessions += 1

    if not _announcement(sunday):
        title_ar, title_en = _announcement_titles(sunday)
        skills = "، ".join(dict.fromkeys(t("ch.skill." + c.skill, lang="ar") for c in rows))
        prompt_ar = f"تحديات هذا الأسبوع في «طريق التكلّم»: {skills}. انضمي من صفحة الكورسات المجانية."
        prompt_en = "This week's Way to Speak challenges are live. Join from the free courses page."
        if sessions:
            prompt_ar += " ومواعيد الجلسات المباشرة مع المدرّبات في صفحة الفعاليات."
            prompt_en += " The live sessions with the trainers are on the events page."
        db.session.add(DiscussionTopic(category="speaking_practice", kind="announcement", title_ar=title_ar,
                                       title_en=title_en, prompt_ar=prompt_ar, prompt_en=prompt_en,
                                       is_published=True, created_by_id=current_user.id))
        link = url_for("learning.index") + "#challenges"
        for u in User.query.filter_by(is_active_account=True):
            notify(u.id, "notif.announcement", link, title=title_en, title_ar=title_ar)
    db.session.commit()
    flash(t("chw.announced"), "success")
    return redirect(url_for("admin.challenges") + f"#week-{sunday.isoformat()}")


def _sunday(value):
    try:
        return week_start(date.fromisoformat(value or ""))
    except ValueError:
        return None


def _announcement_titles(sunday):
    return (f"تحديات الأسبوع {sunday.strftime('%d/%m')} في الكورسات المجانية",
            f"Challenges of the week {sunday.strftime('%d/%m')} in the free courses")


def _announcement(sunday):
    return DiscussionTopic.query.filter_by(kind="announcement", title_ar=_announcement_titles(sunday)[0]).first()


def _event_title(c):
    return f"Live {c.skill}: {c.title_en}"[:160]


def _live_event(c, starts, duration):
    """The day's live session as an official event with its own room (members can RSVP and get the usual
    event reminders). Not added twice for the same challenge and time."""
    title = _event_title(c)
    ev = Event.query.filter_by(title=title, starts_at=starts).first()
    if ev:
        return ev
    host = c.trainer_id or current_user.id
    room = PracticeRoom(title=title, level=c.level, capacity=30, host_id=host, duration_minutes=duration,
                        ends_at=starts + timedelta(minutes=duration + 30))
    db.session.add(room)
    db.session.flush()
    page = url_for("learning.challenge", challenge_id=c.id, _external=True)
    ev = Event(kind="official", title=title, event_type="study", level=c.level, starts_at=starts,
               duration_minutes=duration, capacity=30, created_by_id=host, room_id=room.id, is_featured=True,
               description=f"{c.title_ar}\n{c.description_ar or ''}\n\n{c.description_en or ''}\n\n{page}".strip())
    db.session.add(ev)
    db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=host))
    return ev


def _site():
    return (current_app.config.get("SITE_URL") or request.host_url).rstrip("/")


def announcement_text(sunday, rows, slots=None):
    """Ready-to-copy Arabic text for Telegram / WhatsApp. Shown to the admin only; nothing is sent."""
    slots = load_slots() if slots is None else slots
    lines = [f"✨ جدول «طريق التكلّم» هذا الأسبوع في قلعة البنات ({sunday.strftime('%d/%m')} – "
             f"{(sunday + timedelta(days=6)).strftime('%d/%m')}) ✨", ""]
    for c in rows:
        slot = slot_for(c, slots)
        day = DAYS_AR[(c.starts_on.weekday() + 1) % 7]
        when = f"{day} {c.starts_on.strftime('%d/%m')}" + (f" · {time_label(slot['time'])}" if slot else "")
        skill = t("ch.skill." + c.skill, lang="ar")
        who = f" · مع {c.trainer.full_name}" if c.trainer else ""
        extra = " (مدرّبة متخصصة)" if c.skill == "grammar" and c.trainer else ""
        lines.append(f"{ICONS.get(c.skill, '⭐')} {when}: {skill}: {c.title_ar}{who}{extra}")
    lines += [
        "",
        "⏰ المواعيد بتوقيت مكة (السودان قبلها بساعة).",
        "",
        "كيف تشاركين؟",
        "١. ادخلي الكورسات المجانية واضغطي «انضمي».",
        "٢. احضري الجلسة المباشرة أو شاهدي الدرس، وتدرّبي كل يوم بضع دقائق.",
        "٣. أرسلي مهمتكِ (تسجيل صوتي أو نص) قبل نهاية الأسبوع.",
        "",
        "🏅 كل تحدٍّ تُكملينه يضيف نقاطًا لقلعتكِ ودقائق لساعات تدريبكِ، و3 تحديات تمنحكِ شارة «بطلة التحديات».",
        "التحديات مجانية لكل العضوات 💜",
        "",
        f"🔗 {_site()}/learning/#challenges",
    ]
    return "\n".join(lines)
