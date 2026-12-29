"""Abeer's private messages around the level test, sent by the bot with each member's own name and level.

The words and the steps are Abeer's marketing plan «رسائل الخاص وخطة كل مستوى» (2026-12-29,
https://claude.ai/artifact/9JGDybMguq1XDdgVopMkgZ): change them there and here together. They are in Arabic for every
member, as in the plan.

1. hi      her result is out: a welcome with her level and one question (what does she want English for?).
2. plan    right after it: the four-week plan from her level to the next one.
3. answer  she presses a button or writes her answer: what to record about, and an invitation to the rooms (reply()).
4. quiet   two days later without an answer: one soft question, once. Not while the messages of days 1, 3, 7 and 21
           after sign-up write to her (signup_nudges.py), as the plan says.
5. month   30 days after the test: she can take it again for free.
And "join": she signed up and linked the bot but has not taken the test: a welcome with its link. If she then writes
her level to the bot, she gets the plan of that level (reply()).

Rules of the plan: never promise that a trainer will hear her recordings, and no paid course in these messages.

The background loop looks every minute. 1 and 2 go out at once while she is on the site (AWAKE), otherwise in her waking
hours; tests of the last KEEP days count too, so members who tested before, or link the bot later, get their plan. Only
the newest test counts. Older tests, 4 and 5 give way to the daily limit of the streak messages.
Who: members who linked the bot and kept its messages on (My Castle, /streak_off). Claimed in TaskNudge (kind "level",
key = the test, with the step behind it) before sending. LEVEL_PLANS=0 switches everything off.
"""
import html
import re
from datetime import timedelta

from flask import current_app

from ..courses.tasks import local_day
from ..extensions import db
from ..models import AbsenceNudge, MemberProfile, PlacementAttempt, Role, TaskNudge, User, MEMBER
from ..models.base import utcnow
from . import absence, bot
from .streak_nudges import DAY_MAX, KINDS, OWN_MAX, OWN_MAX_STUDENT
from .streak_nudges import TEXT as STREAK_TEXT
from .task_nudges import TASK, WAKING, _claim, offset_of

KIND = "level"
KEEP = timedelta(days=30)            # after that she can take a new test
FRESH = timedelta(days=1)
AWAKE = timedelta(minutes=45)        # User.last_seen_at is written at most every 30 minutes
JOIN_AFTER, JOIN_UNTIL = timedelta(minutes=30), timedelta(days=1)      # she may be taking the test right now
QUIET_FROM, QUIET_UNTIL = timedelta(days=2), timedelta(days=5)
MONTH_LATE = timedelta(days=5)
HOURS = (17, 21)                     # her local hours for "quiet" and "month"
ASKED_FOR = timedelta(days=14)       # how long a written "work" is an answer to our question
PER_ROUND = 20                       # the other reminders wait for this one

HI = ("أهلًا {name} 🌸 معاك عبير من القلعة.\n\n"
      "{well}مستواك هسي {level}{next}. {sentence}\n\n"
      "جهزت ليك خطة لشهر كامل على مستواك، وبرسلها ليك هسي.\n\n"
      "بس قولي لي: دايرة الإنجليزي لشنو أكتر، الشغل ولا الدراسة ولا الونسة والسفر؟")
WELL = "مبروك، عملتي أول خطوة! "
WELL_AGAIN = "مبروك! "                # she has taken the test before
SENTENCE = {
    "A1": "يعني بديتي، والباقي جمل قصيرة تقوليها كل يوم لحدي ما تتعودي.",
    "A2": "يعني عندك الأساس، والباقي إنك تربطي الجمل وتحكي بيها حكاية كاملة.",
    "B1": "يعني الكلام عندك موجود، والباقي إنك تطوّليه وتقولي رأيك براحتك.",
    "B2": "يعني بتتكلمي كويس، والباقي الدقة والنقاش في مواضيع أصعب.",
    "C1": "يعني مستواك عالي، والباقي إنك تحافظي عليه وتتكلمي أكتر.",
}
NEXT = {"A1": "A2", "A2": "B1", "B1": "B2", "B2": "C1"}
JOIN = ("أهلًا {name} 🌸 معاك عبير من القلعة. نورتينا!\n\n"
        "دايرة أرسل ليك خطة على مستواك إنتي، فمحتاجة أعرفه أول. الاختبار 5 دقايق بصوتك، وما فيه نجاح ورسوب: "
        "{site}/level?ref=telegram\n\n"
        "لمن تطلع النتيجة، رسلي لي المستوى هنا، والخطة بتجيك طوالي.")
PLAN = {
    "A1": ("خطتك من A1 إلى A2 ✨", "20 دقيقة في اليوم، براك وفي وقتك.",
           "الأسبوع 1، الأصوات والتعارف: كرري صوتين كل يوم بصوت عالي، وعرّفي نفسك بجملة.",
           "الأسبوع 2، عبارات كل يوم: درسين محادثة، وسجّلي تعريف بنفسك لدقيقة.",
           "الأسبوع 3، التكرار مع المتحدث: 10 دقايق كل يوم مع حوار قصير، و5 كلمات جداد.",
           "الأسبوع 4، الفرق: سجّلي تعريفك تاني، وقارني بين التسجيلين.",
           "المهام بروابطها جوة حسابك: {site}/my-castle/plan",
           "ابدئي الليلة بحاجة واحدة: قولي اسمك وبلدك وحاجة بتحبيها بالإنجليزي، بصوت عالي، 3 مرات 🌸"),
    # The links are in the message: "My plan" on the site starts easier than this one (A1 and A2 share a plan there).
    "A2": ("خطتك من A2 إلى B1 ✨", "20 دقيقة في اليوم، براك وفي وقتك.",
           "كل يوم: 10 دقايق اسمعي وكرري بصوت عالي، و10 دقايق اتكلمي إنتي.",
           "الأسبوع 1: احكي عن نفسك وعن يومك.",
           "الأسبوع 2: احكي عن حاجة حصلت ليك زمان.",
           "الأسبوع 3: قولي رأيك، ومعاه السبب: I think... because...",
           "الأسبوع 4: سجّلي حكاية من دقيقتين، وقارنيها بأول تسجيل.",
           "للاستماع والتكرار: https://learningenglish.voanews.com/p/5644.html",
           "لدروس المحادثة: https://learnenglish.britishcouncil.org/free-resources/speaking/a2",
           "ابدئي الليلة بحاجة واحدة: سجّلي دقيقة عن نفسك واحتفظي بيها. بعد شهر حتسمعي الفرق بنفسك 🌸"),
    "B1": ("خطتك من B1 إلى B2 ✨", "30 دقيقة في اليوم، براك وفي وقتك.",
           "الأسبوع 1، الاستماع: 3 حلقات من 6 Minute English. اسمعي، وبعدها كرري دقيقة بصوتك.",
           "الأسبوع 2، الكلام الطبيعي: درسين محادثة، وسجّلي رأيك في موضوع لدقيقتين.",
           "الأسبوع 3، العبارات: عبارتين جداد كل يوم، وقوليهم في جمل عن حياتك.",
           "الأسبوع 4، الفرق: سجّلي نفس الموضوع تاني، وقارني بين التسجيلين.",
           "المهام بروابطها جوة حسابك: {site}/my-castle/plan",
           "ابدئي الليلة بحاجة واحدة: سجّلي دقيقة عن يومك واحتفظي بيها. بعد شهر حتسمعي الفرق بنفسك 🌸"),
    "B2": ("خطتك من B2 إلى C1 ✨", "40 دقيقة في اليوم، براك وفي وقتك.",
           "الأسبوع 1، الطلاقة: محاضرة TED قصيرة، كرريها جملة جملة: https://www.ted.com/talks",
           "الأسبوع 2، الرأي: سجّلي 3 دقايق عن موضوع، ومعاه مثال من حياتك.",
           "الأسبوع 3، النقاش: 3 حجج مع و3 ضد، وقوليهم من غير ما تقري.",
           "الأسبوع 4، الفرق: سجّلي موضوع الأسبوع 2 تاني، وقارني.",
           "لدروس المحادثة: https://learnenglish.britishcouncil.org/free-resources/speaking/b2",
           "ابدئي الليلة بحاجة واحدة: قولي رأيك في آخر حاجة شفتيها أو قريتيها، دقيقتين من غير ما تقيفي 🌸"),
}
PLAN["C1"] = PLAN["B2"]
GOALS = {      # what she wants English for: (button, our answer)
    "work": ("الشغل", "حلو! خلي مواضيع تسجيلاتك عن شغلك: عرّفي نفسك، واحكي عن يوم في الشغل، وجاوبي على سؤال مقابلة."),
    "study": ("الدراسة", "حلو! خلي مواضيع تسجيلاتك عن دراستك: لخصي محاضرة في دقيقة، واسألي سؤال، وقولي رأيك."),
    "fun": ("الونسة والسفر", "حلو! خلي مواضيع تسجيلاتك عن حياتك: يومك، ورحلة، وحكاية حصلت ليك."),
}
INVITE = ("ولمن تحبي تجربي الكلام مع زول، شهرك المجاني فيه غرف مع بنات زيك، ومدرّبة محادثة آلية تتمرني معاها براك. "
          "ادخلي واسمعي بس أول مرة، عادي جدًا 🌸")
QUIET = ("أهلًا {name} 🌸 قدرتي تسجلي الدقيقة الأولى؟ لو الخطة تقيلة عليك، ابدئي بـ5 دقايق بس. "
         "ولو في حاجة وقفتك، قولي لي.")
# The plan asks for this reminder without giving its words.
MONTH = ("أهلًا {name} 🌸 كملتي شهر من اختبار مستواك. هسي بتقدري تعيديه مجانًا، وتشوفي الفرق بنفسك: {site}/placement/")

SAID = {"work": r"شغل|العمل|للعمل|وظيف|^(for )?(my )?(work|job)\b", "study": r"دراس|جامع|^(for )?(my )?(study|studies|studying|university)\b",
        "fun": r"ونس|سفر|أسافر|اسافر|^(for )?(travel|chat|fun)"}
LEVEL = re.compile(r"(?<![a-z0-9])([ab][12]|c1)(?![a-z0-9])", re.I)


def on():
    return bool(current_app.config.get("LEVEL_PLANS", True) and bot.enabled())


def plan_text(cefr):
    return "\n\n".join(PLAN[cefr]).format(site=bot.site_url())


def _level(a):
    """(the level as she reads it, the exact one or None, whose plan she gets)."""
    from ..placement.level import cefr_of
    cefr = cefr_of(a)
    if cefr:
        return cefr, cefr, cefr
    wide = a.confirmed_level or a.suggested_level      # an old test, or a level the team chose: only the range is known
    return wide.replace("-", " - "), None, wide[:2] if wide[:2] in PLAN else "A1"


def hi_text(a):
    said, cefr, _ = _level(a)
    again = PlacementAttempt.query.filter(PlacementAttempt.user_id == a.user_id, PlacementAttempt.id < a.id).first()
    text = HI.format(name=_name(a.user), well=WELL_AGAIN if again else WELL, level=said,
                     next=f"، والجاي {NEXT[cefr]}" if cefr in NEXT else "", sentence=SENTENCE.get(cefr, ""))
    return text.replace(". \n", ".\n")


def _name(user):
    return html.escape(user.first_name or "")


# ---------------------------------------------------------------- what she writes or presses
def answer(profile, goal):
    """Our reply to what she wants English for, once for each answer; None when there is nothing to say."""
    if goal not in GOALS or not on():
        return None
    now = utcnow()
    day = (now + timedelta(minutes=offset_of(profile))).date()
    row = _claim(profile.user_id, day, "goal", goal, now)
    if row is None:
        return None
    row.telegram_ok = True
    db.session.commit()
    return GOALS[goal][1] + "\n\n" + INVITE


def reply(profile, text):
    """She wrote to the bot: her level (she took the test without signing in), or the answer to our question.
    None: something else, which goes to the team as always."""
    if not on() or len(text.split()) > 5 or re.search(r"[؟?]|كورس|course", text, re.I):
        return None
    levels = {x.upper() for x in LEVEL.findall(text)}
    if len(levels) == 1:
        return plan_text(levels.pop())
    asked = TaskNudge.query.filter(TaskNudge.user_id == profile.user_id, TaskNudge.kind == KIND, TaskNudge.key.like("%:hi"),
                                   TaskNudge.sent_at > utcnow() - ASKED_FOR).first()
    said = [g for g, words in SAID.items() if re.search(words, text, re.I)]
    return answer(profile, said[0]) if asked and len(said) == 1 else None


# ---------------------------------------------------------------- the round
class _Down(Exception):
    """Telegram does not answer: the next round tries again."""


def _send(user, key, now, text, rows=None):
    """Claim and send one message. True when it reached her."""
    day = (now + timedelta(minutes=offset_of(user.profile))).date()
    row = _claim(user.id, day, KIND, key, now)
    if row is None:
        return False
    result = bot.deliver(user.profile.telegram_chat_id, text, rows=rows)
    if result == bot.UNREACHED:
        db.session.delete(row)
        db.session.commit()
        raise _Down
    row.telegram_ok = result == bot.SENT
    db.session.commit()
    return row.telegram_ok


def _reachable(query):
    return (query.join(MemberProfile, MemberProfile.user_id == User.id).join(Role, Role.id == User.role_id)
            .filter(Role.name == MEMBER, User.is_active_account.is_(True), MemberProfile.telegram_chat_id.isnot(None),
                    MemberProfile.telegram_reminders.is_(True), MemberProfile.streak_reminders.is_(True)))


def _newest(since, until):
    """Every reachable member's newest test, when it was taken between these two moments."""
    ids = db.session.query(db.func.max(PlacementAttempt.id)).group_by(PlacementAttempt.user_id)
    return (_reachable(PlacementAttempt.query.join(User, User.id == PlacementAttempt.user_id))
            .filter(PlacementAttempt.id.in_(ids), PlacementAttempt.created_at > since, PlacementAttempt.created_at <= until)
            .order_by(PlacementAttempt.created_at.desc()).all())


def _sent(user_ids):
    """{(user, key): row} of these messages."""
    return {(n.user_id, n.key): n for n in TaskNudge.query.filter(TaskNudge.kind == KIND, TaskNudge.user_id.in_(user_ids or [0]))}


def _hour(user, now):
    return (now + timedelta(minutes=offset_of(user.profile))).hour


def _awake(user, now, since):
    return max(since, user.last_seen_at or since) > now - AWAKE or WAKING[0] <= _hour(user, now) < WAKING[1]


def _room_today(user, now):
    """Is there room for one more message today? (the limits of streak_nudges.py)"""
    here = timedelta(minutes=offset_of(user.profile))
    day = (now + here).date()
    today = TaskNudge.query.filter(TaskNudge.user_id == user.id, TaskNudge.kind != TASK, TaskNudge.day == day).all()
    away = [a for a in AbsenceNudge.query.filter(AbsenceNudge.user_id == user.id, AbsenceNudge.telegram_ok.is_(True),
                                                 AbsenceNudge.sent_at > now - timedelta(days=1))
            if (a.sent_at + here).date() == day]
    student = any(u.id == user.id for u in absence.students(local_day(now)))
    return len(today) + len(away) < DAY_MAX and sum(n.kind in KINDS for n in today) < (OWN_MAX_STUDENT if student else OWN_MAX)


def run_level_plans(now=None):
    """One round of the background loop. Returns to how many members it wrote."""
    if not on():
        return 0
    now, total = now or utcnow(), 0
    try:
        for step in (_results, _joined, _quiet, _month):
            for wrote in step(now):
                total += bool(wrote)
                if total >= PER_ROUND:
                    return total
    except _Down:
        pass
    return total


def _results(now):
    from ..placement.analyse import resume
    tests = _newest(now - KEEP, now)
    sent = _sent([a.user_id for a in tests])
    for a in tests:
        user, key = a.user, str(a.id)
        if (user.id, key) in sent:
            continue
        if not a.level_known:            # still being heard (a run that died starts again), or no level was found
            resume(a)
            continue
        hi = sent.get((user.id, key + ":hi"))
        if hi is None:
            if not _awake(user, now, a.created_at) or (a.created_at <= now - FRESH and not _room_today(user, now)):
                continue
            if not _send(user, key + ":hi", now, hi_text(a), [[(label, "goal:" + g)] for g, (label, _) in GOALS.items()]):
                continue
        elif not hi.telegram_ok:         # she blocked the bot, or another worker is sending it right now
            continue
        text = plan_text(_level(a)[2])
        if not TaskNudge.query.filter(TaskNudge.user_id == user.id, TaskNudge.kind.in_(KINDS), TaskNudge.key != key + ":hi").first():
            text += "\n\n" + STREAK_TEXT["ar"]["hint"]
        yield _send(user, key, now, text)


def _joined(now):
    new = (_reachable(User.query).filter(User.created_at > now - JOIN_UNTIL, User.created_at <= now - JOIN_AFTER,
                                         ~User.id.in_(db.session.query(PlacementAttempt.user_id))).all())
    sent = _sent([u.id for u in new])
    for user in new:
        if (user.id, "join") not in sent and _awake(user, now, user.created_at):
            yield _send(user, "join", now, JOIN.format(name=_name(user), site=bot.site_url()))


def _quiet(now):
    from . import signup_nudges
    rows = (TaskNudge.query.filter(TaskNudge.kind == KIND, TaskNudge.telegram_ok.is_(True), TaskNudge.sent_at <= now - QUIET_FROM,
                                   TaskNudge.sent_at > now - QUIET_UNTIL).all())
    plans = {n.user_id: n for n in rows if n.key.isdigit()}
    if not plans:
        return
    sent = _sent(list(plans))
    last_day = max(day + late for day, late in signup_nudges.LATE.items())
    for user in _reachable(User.query).filter(User.id.in_(plans)).all():
        plan = plans[user.id]
        followed = signup_nudges.wants(user.profile) and (now - user.created_at).days <= last_day
        if (followed or (user.id, plan.key + ":quiet") in sent or not HOURS[0] <= _hour(user, now) < HOURS[1]
                or any(uid == user.id and k.isdigit() and int(k) > int(plan.key) for uid, k in sent)
                or TaskNudge.query.filter(TaskNudge.user_id == user.id, TaskNudge.kind == "goal", TaskNudge.sent_at >= plan.sent_at).first()
                or AbsenceNudge.query.filter(AbsenceNudge.user_id == user.id, AbsenceNudge.step == absence.REPLIED,
                                             AbsenceNudge.sent_at >= plan.sent_at).first()
                or not _room_today(user, now)):
            continue
        yield _send(user, plan.key + ":quiet", now, QUIET.format(name=_name(user)))


def _month(now):
    from ..placement.routes import RETAKE_DAYS
    days = timedelta(days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS)))
    tests = _newest(now - days - MONTH_LATE, now - days)
    sent = _sent([a.user_id for a in tests])
    for a in tests:
        if ((a.user_id, f"{a.id}:month") not in sent and HOURS[0] <= _hour(a.user, now) < HOURS[1] and _room_today(a.user, now)):
            yield _send(a.user, f"{a.id}:month", now, MONTH.format(name=_name(a.user), site=bot.site_url()))
