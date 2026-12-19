"""The weekly challenge plan: every week (Sunday to Saturday) has 2-3 pronunciation / shadowing challenges
and one grammar challenge led by the specialist trainer.

On /admin/challenges the admin sees the next weeks as a grid (with what is missing), prepares a week's
drafts from a ready bank of topics in one click, then "publishes and announces" it: the drafts go live,
the grammar trainer's live lesson is added to the events calendar (optional), members get an announcement
on the community page with a notification, and a ready-to-copy Arabic text is shown for Telegram / WhatsApp.
Nothing here posts outside the platform.
"""
from datetime import date, datetime, timedelta

from flask import request, redirect, url_for, flash, current_app
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import Challenge, DiscussionTopic, Event, EventRSVP, PracticeRoom, User
from ..services import notify
from .challenge_routes import ALL_STAFF, _trainers
from .routes import bp, _confirm

PLAN_WEEKS = 4                 # weeks shown in the admin grid (this week + 3)
VOICE_SKILLS = ("pronunciation", "shadowing")
VOICE_TARGET = (2, 3)          # 2 or 3 pronunciation / shadowing challenges a week
GRAMMAR_TARGET = 1
# order of the voice challenges in a week: 2 = pronunciation + shadowing, 3 = one more pronunciation
VOICE_ORDER = ["pronunciation", "shadowing", "pronunciation"]
SKILL_ORDER = {"pronunciation": 0, "shadowing": 1, "grammar": 2, "vocabulary": 3}
DAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def _c(skill, level, title_en, title_ar, description_en, description_ar, task_en, task_ar):
    return dict(skill=skill, level=level, title_en=title_en, title_ar=title_ar, description_en=description_en,
                description_ar=description_ar, task_en=task_en, task_ar=task_ar)


# Ready topics, chosen for Arabic speakers. The planner takes the next one not used yet.
BANK = {
    "pronunciation": [
        _c("pronunciation", "A1-A2", "P or B? park, bark, people",
           "P أم B؟ park, bark, people",
           "Arabic has no /p/, so 'park' often sounds like 'bark'. /p/ has a puff of air: hold a tissue in front "
           "of your lips, it should move for P and stay still for B.",
           "لا يوجد صوت /p/ في العربية، لذلك تُنطق park كثيرًا مثل bark. صوت /p/ يخرج معه نفَس: ضعي منديلًا أمام "
           "شفتيكِ، يتحرّك مع P ولا يتحرّك مع B.",
           "Record: \"Please pass the purple paper, Bob.\" Send the link to your voice note.",
           "سجّلي: \"Please pass the purple paper, Bob.\" وأرسلي رابط التسجيل."),
        _c("pronunciation", "A1-A2", "V or F? very, fine, have",
           "V أم F؟ very, fine, have",
           "/f/ and /v/ use the same mouth shape (top teeth on the bottom lip). /v/ adds your voice: put a hand on "
           "your throat and feel it buzz.",
           "صوتا /f/ و/v/ لهما شكل الفم نفسه (الأسنان العليا على الشفة السفلى)، لكن /v/ يهتزّ معه الحلق: ضعي يدكِ "
           "على حلقكِ وستشعرين بالاهتزاز.",
           "Record: \"Five very lovely views of the river.\"",
           "سجّلي: \"Five very lovely views of the river.\""),
        _c("pronunciation", "A1-A2", "Ship or sheep? short and long i",
           "Ship أم Sheep؟ الياء القصيرة والطويلة",
           "/ɪ/ (ship, sit, live) is short and relaxed; /iː/ (sheep, seat, leave) is long with a smile. "
           "Mixing them changes the meaning.",
           "الصوت /ɪ/ (ship, sit, live) قصير ومرتخٍ، و/iː/ (sheep, seat, leave) طويل مع ابتسامة. الخلط بينهما "
           "يغيّر المعنى.",
           "Record these pairs: ship / sheep, sit / seat, live / leave, fill / feel.",
           "سجّلي هذه الأزواج: ship / sheep, sit / seat, live / leave, fill / feel."),
        _c("pronunciation", "A2-B1", "-ed endings: /t/, /d/, /ɪd/",
           "نهاية ‎-ed‎: ‏/t/ و/d/ و/ɪd/",
           "Past -ed has three sounds: /t/ after voiceless sounds (walked), /d/ after voiced ones (played), "
           "and /ɪd/ only after t or d (wanted, needed).",
           "نهاية الماضي ‎-ed‎ لها ثلاثة أصوات: /t/ بعد الأصوات المهموسة (walked)، و/d/ بعد المجهورة (played)، "
           "و/ɪd/ فقط بعد t أو d (wanted, needed).",
           "Record 6 sentences about yesterday using: worked, cleaned, visited, watched, called, needed.",
           "سجّلي 6 جمل عن يوم أمس باستخدام: worked, cleaned, visited, watched, called, needed."),
        _c("pronunciation", "A2-B1", "No extra vowel: street, school, spring",
           "بلا حرف زائد: street, school, spring",
           "Arabic speakers often add a vowel before or inside clusters ('istreet', 'sipring'). Start straight "
           "with the s and glide into the next sound.",
           "كثيرًا ما نضيف حرفًا قبل الحروف المتتالية أو بينها (إستريت، سبرينق). ابدئي بحرف s مباشرة وانتقلي بسلاسة "
           "إلى الحرف التالي.",
           "Record: \"Six strong students study in the school in spring.\"",
           "سجّلي: \"Six strong students study in the school in spring.\""),
        _c("pronunciation", "B1-B2", "Word stress: PHOtograph, phoTOgraphy",
           "نبر الكلمة: PHOtograph, phoTOgraphy",
           "In English one syllable is louder and longer. The wrong stress makes a correct word hard to understand. "
           "Listen for the strong beat and clap it.",
           "في الإنجليزية مقطع واحد أعلى وأطول من غيره. النبر الخاطئ يجعل الكلمة الصحيحة صعبة الفهم. استمعي للمقطع "
           "القوي وصفّقي معه.",
           "Record: photograph, photography, photographic; comfortable, vegetable, interesting.",
           "سجّلي: photograph, photography, photographic; comfortable, vegetable, interesting."),
        _c("pronunciation", "B1-B2", "Linking words: an apple, turn it off",
           "وصل الكلمات: an apple, turn it off",
           "Fluent speakers join a final consonant to the next vowel: 'turn it off' sounds like 'tur-ni-toff'. "
           "This makes you sound natural and helps you understand fast speech.",
           "المتحدثون بطلاقة يصلون الحرف الساكن الأخير بالحرف المتحرك بعده: turn it off تُسمع tur-ni-toff. هذا يجعل "
           "كلامكِ طبيعيًا ويساعدكِ على فهم الكلام السريع.",
           "Record: \"Pick it up, put it on, and turn it off at eleven.\"",
           "سجّلي: \"Pick it up, put it on, and turn it off at eleven.\""),
        _c("pronunciation", "B1-B2", "Question intonation: up or down?",
           "نغمة السؤال: صعودًا أم نزولًا؟",
           "Yes/no questions usually go up at the end (Are you ready?↗). Wh- questions usually go down "
           "(Where do you live?↘).",
           "أسئلة نعم/لا ترتفع نغمتها في آخرها عادة (Are you ready?↗)، وأسئلة Wh تنخفض (Where do you live?↘).",
           "Record 3 yes/no questions and 3 wh- questions you would ask a new friend.",
           "سجّلي 3 أسئلة نعم/لا و3 أسئلة Wh تسألينها لصديقة جديدة."),
    ],
    "shadowing": [
        _c("shadowing", "A1-A2", "Introducing yourself",
           "التعريف بنفسكِ",
           "Play the clip every day. Day 1-2: listen with the transcript. Day 3-5: speak with the speaker at the "
           "same time. Day 6-7: record yourself and compare.",
           "شغّلي المقطع كل يوم. اليوم 1-2: استمعي مع النص. اليوم 3-5: تكلّمي مع المتحدثة في الوقت نفسه. "
           "اليوم 6-7: سجّلي صوتكِ وقارني.",
           "Send a recording of you introducing yourself in the same rhythm (30-60 seconds).",
           "أرسلي تسجيلًا تعرّفين فيه بنفسكِ بالإيقاع نفسه (30 إلى 60 ثانية)."),
        _c("shadowing", "A2-B1", "Ordering at a café",
           "الطلب في المقهى",
           "A short café conversation. Copy the speaker's speed, pauses and polite tone (Could I have..., "
           "I'd like...).",
           "محادثة قصيرة في مقهى. قلّدي سرعة المتحدثة ووقفاتها ونبرتها المهذّبة (Could I have…، I'd like…).",
           "Record the customer's lines, then one new order of your own.",
           "سجّلي جمل الزبونة، ثم طلبًا جديدًا من عندكِ."),
        _c("shadowing", "A2-B1", "A phone call",
           "مكالمة هاتفية",
           "Phone calls are hard because there is no face to help. Shadow a short call: greeting, asking, "
           "confirming, saying goodbye.",
           "المكالمات صعبة لأنكِ لا ترين الوجه. قلّدي مكالمة قصيرة: التحية، السؤال، التأكيد، الوداع.",
           "Record yourself shadowing the whole call once without stopping.",
           "سجّلي نفسكِ وأنتِ تقلّدين المكالمة كاملة مرة واحدة دون توقّف."),
        _c("shadowing", "B1-B2", "Telling a short story",
           "رواية قصة قصيرة",
           "A one-minute personal story in the past. Notice how the speaker slows down for the important part "
           "and links the words.",
           "قصة شخصية مدتها دقيقة بصيغة الماضي. لاحظي كيف تبطئ المتحدثة عند الجزء المهم وكيف تصل الكلمات.",
           "Shadow the story, then tell one short story of your own in the same style.",
           "قلّدي القصة، ثم احكي قصة قصيرة من عندكِ بالأسلوب نفسه."),
        _c("shadowing", "B1-B2", "Answering a job interview question",
           "إجابة سؤال في مقابلة عمل",
           "\"Tell me about yourself.\" Shadow a clear, confident answer: calm speed, strong words stressed, "
           "short pauses.",
           "\"Tell me about yourself.\" قلّدي إجابة واضحة وواثقة: سرعة هادئة، نبر على الكلمات المهمة، ووقفات قصيرة.",
           "Record your own answer (about one minute) after a week of shadowing.",
           "سجّلي إجابتكِ أنتِ (حوالي دقيقة) بعد أسبوع من التقليد."),
        _c("shadowing", "B2-C1", "Giving your opinion",
           "إبداء الرأي",
           "A short opinion talk (I believe..., On the other hand...). Copy how the speaker moves up and down to "
           "show contrast.",
           "حديث قصير عن رأي (I believe…، On the other hand…). قلّدي كيف ترفع المتحدثة صوتها وتخفضه لتُظهر المقارنة.",
           "Shadow the clip, then record your opinion on the same topic in one minute.",
           "قلّدي المقطع، ثم سجّلي رأيكِ في الموضوع نفسه خلال دقيقة."),
    ],
    "grammar": [
        _c("grammar", None, "Present perfect or past simple?",
           "المضارع التام أم الماضي البسيط؟",
           "A short lesson with the trainer, then a live room where you practise in small groups: "
           "I have visited... (experience) vs I visited... last year (finished time).",
           "درس قصير مع المدرّبة، ثم غرفة مباشرة تتدرّبن فيها في مجموعات صغيرة: I have visited… (تجربة) "
           "مقابل I visited… last year (زمن منتهٍ).",
           "Write 5 true sentences: 3 with the present perfect and 2 with the past simple.",
           "اكتبي 5 جمل صحيحة عنكِ: 3 بالمضارع التام و2 بالماضي البسيط."),
        _c("grammar", None, "A, an or the?",
           "‏a أم an أم the؟",
           "Articles are the most common mistake for Arabic speakers. Learn when to use a/an (first time), "
           "the (we both know it) and no article (general ideas).",
           "أدوات التعريف والتنكير أكثر خطأ شائع عند المتحدثات بالعربية. تعلّمي متى نستخدم a/an (أول مرة) "
           "وthe (نعرفه كلانا) وبلا أداة (الأفكار العامة).",
           "Describe your room in 6 sentences, using a, an and the correctly.",
           "صفي غرفتكِ في 6 جمل مستخدمةً a وan وthe بشكل صحيح."),
        _c("grammar", None, "In, on or at? Time words",
           "‏in أم on أم at؟ مع الوقت",
           "at 5 o'clock, on Monday, in December: one clear rule with lots of speaking practice in the live room.",
           "at 5 o'clock وon Monday وin December: قاعدة واحدة واضحة مع تدريب كثير على الكلام في الغرفة المباشرة.",
           "Write your weekly routine in 6 sentences with in, on and at.",
           "اكتبي روتينكِ الأسبوعي في 6 جمل باستخدام in وon وat."),
        _c("grammar", None, "Will or going to?",
           "‏will أم going to؟",
           "Plans you have already made (I'm going to start a course) vs quick decisions and predictions "
           "(I'll help you!).",
           "الخطط التي قرّرتِها مسبقًا (I'm going to start a course) مقابل القرارات السريعة والتوقّعات (I'll help you!).",
           "Write 3 plans for next month with going to and 3 promises with will.",
           "اكتبي 3 خطط للشهر القادم بـ going to و3 وعود بـ will."),
        _c("grammar", None, "Asking questions correctly",
           "طرح الأسئلة بشكل صحيح",
           "Do/does/did and word order: 'Where do you work?' not 'Where you work?'. We practise asking each other "
           "in the live room.",
           "do/does/did وترتيب الكلمات: ‏'Where do you work?' وليس 'Where you work?'. نتدرّب على سؤال بعضنا في الغرفة المباشرة.",
           "Write 6 questions you would ask a new colleague.",
           "اكتبي 6 أسئلة تسألينها لزميلة جديدة."),
        _c("grammar", None, "Should, must, have to",
           "‏should وmust وhave to",
           "Advice (you should), strong rules (you must) and what is necessary (I have to). Real examples from "
           "home, study and work.",
           "النصيحة (you should) والقواعد الصارمة (you must) وما هو ضروري (I have to). أمثلة حقيقية من البيت والدراسة والعمل.",
           "Write 5 pieces of advice for a new member of the Castle.",
           "اكتبي 5 نصائح لعضوة جديدة في القلعة."),
        _c("grammar", None, "If I study, I will...: first conditional",
           "‏If I study, I will…: الشرط الأول",
           "Real possibilities in the future: If + present, will + verb. Then we chain conditionals together in "
           "a fun group game.",
           "احتمالات حقيقية في المستقبل: If + مضارع، will + فعل. ثم نربط الجمل الشرطية في لعبة جماعية ممتعة.",
           "Write a chain of 5 conditional sentences (If I wake up early, I will...).",
           "اكتبي سلسلة من 5 جمل شرطية (If I wake up early, I will…)."),
        _c("grammar", None, "Bigger, the biggest: comparing",
           "المقارنة: bigger وthe biggest",
           "Comparatives and superlatives, including more/most and the irregular good-better-best.",
           "صيغ المقارنة والتفضيل، ومنها more/most والشاذّة good-better-best.",
           "Compare two cities you know in 6 sentences.",
           "قارني بين مدينتين تعرفينهما في 6 جمل."),
    ],
}


def week_start(d):
    """The Sunday that starts d's week (the Castle's week runs Sunday to Saturday)."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def week_challenges(sunday):
    """Weekly challenges that start inside this Sunday-Saturday week."""
    rows = (Challenge.query.filter(Challenge.period == "weekly", Challenge.starts_on >= sunday,
                                   Challenge.starts_on <= sunday + timedelta(days=6))
            .order_by(Challenge.id).all())
    return sorted(rows, key=lambda c: (SKILL_ORDER.get(c.skill, 9), c.id))


def week_plan(today=None):
    """This week and the next ones, each with its challenges and what is still missing."""
    first = week_start(today or date.today())
    weeks = []
    for i in range(PLAN_WEEKS):
        sunday = first + timedelta(weeks=i)
        rows = week_challenges(sunday)
        voice = [c for c in rows if c.skill in VOICE_SKILLS]
        grammar = [c for c in rows if c.skill == "grammar"]
        weeks.append(dict(start=sunday, end=sunday + timedelta(days=6), rows=rows, voice=voice, grammar=grammar,
                          drafts=sum(1 for c in rows if not c.is_published),
                          ready=len(voice) >= VOICE_TARGET[0] and len(grammar) >= GRAMMAR_TARGET,
                          announced=_announcement(sunday) is not None,
                          text=announcement_text(sunday, rows) if rows else ""))
    return weeks


def _next_topic(skill, used, n):
    bank = BANK[skill]
    for item in bank:
        if item["title_en"] not in used:
            return item
    return bank[n % len(bank)]          # every topic used once: start the list again


def _staff_id(name):
    value = request.form.get(name, type=int)
    return value if value in {u.id for u in _trainers()} else None


@bp.route("/challenges/week", methods=["POST"])
@role_required(*ALL_STAFF)
def challenge_week_prepare():
    """Add the missing challenges of one week as drafts, from the topic bank, with their trainers."""
    _confirm()
    sunday = _sunday(request.form.get("week"))
    if not sunday:
        flash(t("chw.bad_week"), "error")
        return redirect(url_for("admin.challenges") + "#week-plan")
    count = request.form.get("voice_count", type=int)
    count = count if count in VOICE_TARGET else VOICE_TARGET[0]
    coach, grammar_trainer = _staff_id("voice_trainer_id"), _staff_id("grammar_trainer_id")
    rows = week_challenges(sunday)
    used = {c.title_en for c in Challenge.query.with_entities(Challenge.title_en)}
    wanted = VOICE_ORDER[:count] + ["grammar"] * GRAMMAR_TARGET
    have = [c.skill for c in rows]
    added = 0
    for i, skill in enumerate(wanted):
        if skill in have:
            have.remove(skill)          # already planned this week
            continue
        topic = _next_topic(skill, used, (sunday.toordinal() // 7) + i)
        used.add(topic["title_en"])
        db.session.add(Challenge(created_by_id=current_user.id, period="weekly", starts_on=sunday,
                                 ends_on=sunday + timedelta(days=6), is_published=False,
                                 trainer_id=grammar_trainer if skill == "grammar" else coach, **topic))
        added += 1
    db.session.commit()
    flash(t("chw.prepared", n=added), "success" if added else "info")
    return redirect(url_for("admin.challenges") + f"#week-{sunday.isoformat()}")


@bp.route("/challenges/week/announce", methods=["POST"])
@role_required(*ALL_STAFF)
def challenge_week_announce():
    """Publish a week's drafts, add the grammar live lesson to the events calendar (when a time is given)
    and post one announcement on the community page with a notification to every member."""
    _confirm()
    sunday = _sunday(request.form.get("week"))
    rows = week_challenges(sunday) if sunday else []
    if not rows:
        flash(t("chw.nothing"), "error")
        return redirect(url_for("admin.challenges") + "#week-plan")
    for c in rows:
        c.is_published = True

    lesson = None
    raw = request.form.get("lesson_at") or ""
    grammar = next((c for c in rows if c.skill == "grammar"), None)
    if raw and grammar:
        from ..events.timing import member_offset, parse_offset, to_utc
        try:
            local = datetime.strptime(raw, "%Y-%m-%dT%H:%M")
        except ValueError:
            local = None
        off = parse_offset(request.form.get("tzo"))
        off = member_offset() if off is None else off
        if local:
            lesson = _lesson_event(grammar, to_utc(local, off), request.form.get("duration", type=int) or 45)

    if not _announcement(sunday):
        title_ar, title_en = _announcement_titles(sunday)
        skills = "، ".join(dict.fromkeys(t("ch.skill." + c.skill, lang="ar") for c in rows))
        prompt_ar = f"تحديات هذا الأسبوع في مركز التعلّم: {skills}. انضمي من صفحة مركز التعلّم."
        prompt_en = "This week's challenges are live in the learning center. Join from the learning center page."
        if lesson:
            prompt_ar += " ودرس القواعد المباشر مع المدرّبة في صفحة الفعاليات."
            prompt_en += " The live grammar lesson with the trainer is on the events page."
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
    return (f"تحديات الأسبوع {sunday.strftime('%d/%m')} في مركز التعلّم",
            f"Challenges of the week {sunday.strftime('%d/%m')} in the learning center")


def _announcement(sunday):
    return DiscussionTopic.query.filter_by(kind="announcement", title_ar=_announcement_titles(sunday)[0]).first()


def _lesson_event(grammar, starts, duration):
    """The grammar trainer's live lesson as an official event with its own room (members can RSVP and
    get the usual event reminders). Not added twice for the same challenge and time."""
    duration = min(max(duration, 15), 120)
    title = f"Grammar live lesson: {grammar.title_en}"[:160]
    ev = Event.query.filter_by(title=title, starts_at=starts).first()
    if ev:
        return ev
    host = grammar.trainer_id or current_user.id
    room = PracticeRoom(title=title, level=grammar.level, capacity=30, host_id=host, duration_minutes=duration,
                        ends_at=starts + timedelta(minutes=duration + 30))
    db.session.add(room)
    db.session.flush()
    page = url_for("learning.challenge", challenge_id=grammar.id, _external=True)
    ev = Event(kind="official", title=title, event_type="study", level=grammar.level, starts_at=starts,
               duration_minutes=duration, capacity=30, created_by_id=host, room_id=room.id, is_featured=True,
               description=f"{grammar.title_ar}\n{grammar.description_ar or ''}\n\n{grammar.description_en or ''}\n\n{page}".strip())
    db.session.add(ev)
    db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=host))
    return ev


def _site():
    return (current_app.config.get("SITE_URL") or request.host_url).rstrip("/")


def announcement_text(sunday, rows):
    """Ready-to-copy Arabic text for Telegram / WhatsApp. Shown to the admin only; nothing is sent."""
    site = _site()
    lines = [f"✨ تحديات الأسبوع في قلعة البنات ({sunday.strftime('%d/%m')} – {(sunday + timedelta(days=6)).strftime('%d/%m')}) ✨", ""]
    icons = {"pronunciation": "🗣️", "shadowing": "🎧", "grammar": "📘", "vocabulary": "📝"}
    for c in rows:
        level = f" · {c.level}" if c.level else ""
        who = f" · مع {c.trainer.full_name}" if c.trainer and c.skill == "grammar" else ""
        skill = t("ch.skill." + c.skill, lang="ar")
        title = c.title_ar if c.title_ar.startswith(skill) else f"{skill}: {c.title_ar}"
        lines.append(f"{icons.get(c.skill, '⭐')} {title}{level}{who}")
    grammar = next((c for c in rows if c.skill == "grammar"), None)
    lesson = None
    if grammar:
        lesson = (Event.query.filter(Event.title == f"Grammar live lesson: {grammar.title_en}"[:160])
                  .order_by(Event.starts_at.desc()).first())
    lines.append("")
    if lesson:
        local = lesson.starts_at + timedelta(hours=3)
        lines.append(f"📅 درس القواعد المباشر مع المدرّبة المتخصصة: يوم {DAYS_AR[local.weekday()]} "
                     f"{local.strftime('%d/%m')} الساعة {local.strftime('%H:%M')} بتوقيت مكة (السودان قبلها بساعة).")
    elif grammar:
        lines.append("📅 درس القواعد مع المدرّبة المتخصصة: يُعلن موعده داخل المنصة.")
    lines += [
        "",
        "كيف تشاركين؟",
        "١. ادخلي مركز التعلّم واضغطي «انضمي».",
        "٢. شاهدي الدرس وتدرّبي كل يوم بضع دقائق.",
        "٣. أرسلي مهمتكِ (تسجيل صوتي أو نص) قبل نهاية الأسبوع.",
        "",
        "🏅 كل تحدٍّ تُكملينه يضيف نقاطًا لقلعتكِ ودقائق لساعات تدريبكِ، و3 تحديات تمنحكِ شارة «بطلة التحديات».",
        "التحديات مجانية لكل العضوات 💜",
        "",
        f"🔗 {site}/learning/#challenges",
    ]
    return "\n".join(lines)
