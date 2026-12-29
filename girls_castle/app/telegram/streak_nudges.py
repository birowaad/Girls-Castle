"""Warm Telegram messages that keep her flame alight, and what her friends sent her (app/duo.py).

Who: members who linked the bot and did not switch these off (My Castle, or /streak_off in the chat).

About her streak, at most one a day:
- "up"    she reached a milestone today (7, 14, 21... days, in the castle or in course tasks): congratulations.
- "risk"  evening, a streak of RISK_FROM+ days and she has not opened the castle today: a soft reminder. At most
          RISK_PER_WEEK in seven days, and never in the same evening as a task reminder.
- "lost"  the day after a missed day: she can win it back with her points. Not for course students: the absence message
          (absence.py) writes to them that same day.

From her friends: everything since the last message gathered into one.

Together at most one of these a day for a course student (she also gets the task messages) and two for other members, and
none once she got DAY_MAX bot messages that day. Only in her waking hours. Claimed in TaskNudge before sending, so several
workers never send one twice. STREAK_NUDGES=0 switches all of it off.
"""
import html
from datetime import timedelta

from flask import current_app, url_for

from ..courses.tasks import local_day
from ..extensions import db
from ..models import AbsenceNudge, LessonProgress, MemberDay, MemberProfile, Role, StreakNote, TaskNudge, User, MEMBER
from ..models.base import utcnow
from ..streak import MILESTONES, days_word, restore_offer, run, state
from . import absence, bot
from .task_nudges import TASK, WAKING, _claim, _pick, offset_of

DAY_MAX = 3
OWN_MAX, OWN_MAX_STUDENT = 2, 1
RISK_FROM, RISK_PER_WEEK = 3, 3
RISK_HOURS = (20, 23)            # Riyadh: the platform's day ends at midnight there
LOST_HOURS = (10, 17)
NOTE_FOR = timedelta(hours=36)   # a friend's note older than this is only shown in the castle
KINDS = ("streak", "friend", "signup", "level")   # signup_nudges.py and level_plan.py share the limits and the switch

TEXT = {
    "ar": {
        "up_visit": ("🔥 ما شاء الله يا {name}! {days} ورا بعض في القلعة.\nالاستمرار دا هو سر الطلاقة، وانتي ماشة فيهو صاح 🤍",
                     "🎉 يا {name}، {days} والشعلة مولعة!\nفخورين بيكي شديد، والقلعة منورة بيكي 🌸"),
        "up_task": ("🏆 يا {name}، {days} ورا بعض وانتي بتخلصي مهام كورسك!\nدا التزام حقيقي، وصوتك بيكبر كل يوم 🤍",
                    "👑 برافو يا {name}! {days} من المهام بدون انقطاع.\nانتي قدوة للبنات 🌸"),
        "risk": ("🔥 يا {name}، شعلتك ليها {days} مولعة.\nزيارة صغيرة للقلعة الليلة بتخليها منورة 🤍",
                 "🌙 مساء الخير يا {name}!\nباقي شوية على نهاية اليوم، وسلسلتك ({days}) مستنياكي. دقيقتين بس بتكفي 🌷",
                 "✨ يا {name}، {days} من الالتزام شي بيفرح.\nلو عندك دقيقتين الليلة، سلمي على القلعة. ولو اليوم مزحوم، ولا يهمك 🤍"),
        "risk_near": "وبعد يوم واحد بس بتحتفلي بـ{days}! 🎉",
        "lost": "يا {name} 🤍\nشعلتك ارتاحت أمس بعد {days}، ودا بيحصل لأي زول.\nلسه بتقدري ترجعيها بـ{cost} نقطة من نقاطك في القلعة، وتكملي من وين ما وقفتي 🔥",
        "invite": "🤝 {name} عايزة تحافظ على الحماس معاكي {days}! كل واحدة بتشجع التانية.",
        "accept": "🎉 {name} قبلت التحدي! بدأتوا سوا {days} من الحماس.",
        "done": "✅ {name} أنجزت التحدي الرسلتيهو ليها!",
        "cheer": "{icon} من {name}: {text}", "dare": "🎯 تحدي صغير من {name}: {text}",
        "btn": "ادخلي القلعة 🏰", "btn_lost": "رجعي شعلتك 🔥", "btn_friend": "شوفي تحديكم 🤝",
        "hint": "لإيقاف رسائل الحماس والصديقات: /streak_off",
        "off": "وقفنا رسائل الحماس والصديقات ومتابعة البداية. باقي التذكيرات شغالة زي ما هي.\nلترجيعها: /streak_on",
        "on": "رجعنا ليكي رسائل الحماس 🔥\nلإيقافها: /streak_off",
    },
    "en": {
        "up_visit": ("🔥 Wonderful, {name}! {days} in a row in the Castle.\nThis steady rhythm is the secret of fluency 🤍",
                     "🎉 {name}, {days} and the flame is still burning!\nWe're so proud of you 🌸"),
        "up_task": ("🏆 {name}, {days} in a row of course tasks!\nThat is real commitment 🤍",
                    "👑 Bravo, {name}! {days} of tasks without a break 🌸"),
        "risk": ("🔥 {name}, your flame has been burning for {days}.\nOne small visit tonight keeps it alight 🤍",
                 "🌙 Good evening, {name}!\nThe day is nearly over and your streak ({days}) is waiting. Two minutes are enough 🌷",
                 "✨ {name}, {days} of commitment is lovely to see.\nIf you have two minutes tonight, say hello to the Castle. If today is full, that's OK 🤍"),
        "risk_near": "And in just one more day you celebrate {days}! 🎉",
        "lost": "{name} 🤍\nYour flame rested yesterday after {days}. It happens to everyone.\nYou can still win it back for {cost} of your castle points and carry on 🔥",
        "invite": "🤝 {name} wants to keep the streak with you for {days}! You cheer each other on.",
        "accept": "🎉 {name} accepted! Your {days} together have started.",
        "done": "✅ {name} did the challenge you sent her!",
        "cheer": "{icon} From {name}: {text}", "dare": "🎯 A small challenge from {name}: {text}",
        "btn": "Open the Castle 🏰", "btn_lost": "Win it back 🔥", "btn_friend": "See your challenge 🤝",
        "hint": "To stop streak and friend messages: /streak_off",
        "off": "Streak, friend and getting-started messages are off. Other reminders stay on.\nTo turn them back on: /streak_on",
        "on": "Streak messages are back on 🔥\nTo stop them: /streak_off",
    },
}


def set_wanted(profile, on):
    """/streak_on and /streak_off. Returns the reply."""
    profile.streak_reminders = on
    if on:
        profile.telegram_reminders = True
    db.session.commit()
    return TEXT[absence.lang_of(profile.user)]["on" if on else "off"]


def run_streak_nudges(now=None):
    """One round of the background loop: at most one message per member. Returns how many were sent."""
    if not (current_app.config.get("STREAK_NUDGES", True) and bot.enabled()):
        return 0
    now = now or utcnow()
    today = local_day(now)
    members = (User.query.join(MemberProfile, MemberProfile.user_id == User.id).join(Role, Role.id == User.role_id)
               .filter(Role.name == MEMBER, User.is_active_account.is_(True), MemberProfile.telegram_chat_id.isnot(None),
                       MemberProfile.telegram_reminders.is_(True), MemberProfile.streak_reminders.is_(True)).all())
    # friends' notes nobody can be told about, or too late to tell
    StreakNote.query.filter(StreakNote.told.is_(False), StreakNote.created_at < now - NOTE_FOR).update(
        {"told": True}, synchronize_session=False)
    db.session.commit()
    if not members:
        return 0
    ids = [u.id for u in members]
    visits, sent, away, notes = {}, {}, {}, {}
    for uid, day, kind in db.session.query(MemberDay.user_id, MemberDay.day, MemberDay.kind).filter(MemberDay.user_id.in_(ids)):
        visits.setdefault(uid, {"visit": set(), "visit_fix": set(), "task_fix": set()})[kind].add(day)
    for n in TaskNudge.query.filter(TaskNudge.user_id.in_(ids), TaskNudge.kind != TASK, TaskNudge.day >= today - timedelta(days=8)):
        sent.setdefault(n.user_id, []).append((n.kind, n.key, n.day))
    hinted = {uid for (uid,) in db.session.query(TaskNudge.user_id).filter(TaskNudge.user_id.in_(ids), TaskNudge.kind.in_(KINDS))}
    for uid, at in db.session.query(AbsenceNudge.user_id, AbsenceNudge.sent_at).filter(
            AbsenceNudge.user_id.in_(ids), AbsenceNudge.telegram_ok.is_(True), AbsenceNudge.sent_at > now - timedelta(days=1)):
        away.setdefault(uid, []).append(at)
    for n in StreakNote.query.filter(StreakNote.to_id.in_(ids), StreakNote.told.is_(False)).order_by(StreakNote.id):
        notes.setdefault(n.to_id, []).append(n)
    busy = {uid for (uid,) in db.session.query(LessonProgress.user_id).filter(
        LessonProgress.user_id.in_(ids), LessonProgress.status == "completed", LessonProgress.completed_at > now - timedelta(days=1))}
    course = {u.id for u in absence.students(today)}
    total = 0
    for user in members:
        offset = timedelta(minutes=offset_of(user.profile))
        day, hour = (now + offset).date(), (now + offset).hour
        got = [m for m in sent.get(user.id, []) if m[2] == day]
        own = [m for m in got if m[0] in KINDS]
        n_away = sum(1 for at in away.get(user.id, []) if (at + offset).date() == day)
        if (not WAKING[0] <= hour < WAKING[1] or len(got) + n_away >= DAY_MAX
                or len(own) >= (OWN_MAX_STUDENT if user.id in course else OWN_MAX)):
            continue
        lang = absence.lang_of(user)
        message = _friends(user, notes[user.id], lang) if user.id in notes else None
        if message is None and not any(m[0] == "streak" for m in own):
            message = _streak(user, visits.get(user.id), sent.get(user.id, []), own_day=day, now=now, lang=lang,
                              student=user.id in course, busy=user.id in busy, got=got, away=n_away)
        if message is None:
            continue
        kind, key, text, button = message
        if user.id not in hinted:
            text += "\n\n" + TEXT[lang]["hint"]
        row = _claim(user.id, day, kind, key, now)
        if row is None:
            continue
        result = bot.deliver(user.profile.telegram_chat_id, text, (button[0], bot.site_url() + button[1]))
        if result == bot.UNREACHED:        # Telegram is down for now: the next round tries again
            db.session.delete(row)
        else:
            row.telegram_ok = result == bot.SENT
            if kind == "friend":
                for n in notes[user.id]:
                    n.told = True
            total += 1
        db.session.commit()
    return total


def _friends(user, notes, lang):
    from ..duo import CHEERS
    from ..i18n import translate as t
    tx, lines = TEXT[lang], []
    for n in notes[-6:]:
        if n.duo.status in ("declined", "left"):
            continue
        said = t(f"duo.{n.kind}.{n.code}", lang) if n.kind in ("cheer", "dare") else ""
        lines.append(tx[n.kind].format(name=html.escape(n.author.first_name), days=days_word(n.duo.days, lang),
                                       icon=CHEERS.get(n.code, ""), text=said))
    if not lines:
        return None
    return ("friend", f"n{notes[-1].id}", "\n\n".join(lines), (tx["btn_friend"], url_for("member.streak") + "#friends"))


def _streak(user, stored, sent, own_day, now, lang, student, busy, got, away):
    today, tx = local_day(now), TEXT[lang]
    if not stored:
        return None
    kept, fixed = stored["visit"], stored["visit_fix"].__contains__
    n, _ = run(kept, fixed, today, {today})
    name, hour = html.escape(user.first_name or ""), absence.local_now(now).hour
    home = url_for("member.dashboard")

    def said(variants, days):
        return _pick(variants, user.id, own_day).format(name=name, days=days_word(days, lang))
    if busy:
        task = state(user, now)["task"]
        if task["today"] and task["n"] in MILESTONES:
            return "streak", f"{today}:up", said(tx["up_task"], task["n"]), (tx["btn"], url_for("member.streak"))
    if today in kept:
        if n in MILESTONES:
            return "streak", f"{today}:up", said(tx["up_visit"], n), (tx["btn"], url_for("member.streak"))
        return None
    if away:
        return None
    if n >= RISK_FROM and RISK_HOURS[0] <= hour < RISK_HOURS[1]:
        lately = [m for m in sent if m[0] == "streak" and m[1].endswith(":risk") and m[2] > own_day - timedelta(days=7)]
        if len(lately) >= RISK_PER_WEEK or any(m[0] in ("evening", "help") for m in got):
            return None
        text = said(tx["risk"], n)
        if n + 1 in MILESTONES:
            text += "\n" + tx["risk_near"].format(days=days_word(n + 1, lang))
        return "streak", f"{today}:risk", text, (tx["btn"], home)
    if not student and n == 0 and today - timedelta(days=2) in kept and LOST_HOURS[0] <= hour < LOST_HOURS[1]:
        from ..points import balance
        offer = restore_offer(user, state(user, now), now)
        if offer and balance(user)["balance"] >= offer["cost"]:
            return ("streak", f"{today}:lost", tx["lost"].format(name=name, days=days_word(offer["before"], lang), cost=offer["cost"]),
                    (tx["btn_lost"], url_for("member.streak") + "#restore"))
    return None
