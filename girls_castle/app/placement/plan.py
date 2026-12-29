"""A free four-week study plan, built after every placement test from the member's level and her results.

Every step uses something free: British Council graded reading texts, the Thursday club (open to guests) and free external
sites. The plan is rebuilt from the attempt each time, so a new test gives a new plan for the new level."""
import json

from flask import url_for

BC = "https://learnenglish.britishcouncil.org/free-resources"
VOA1 = "https://learningenglish.voanews.com/p/5644.html"
BBC_PRON = "https://www.bbc.co.uk/learningenglish/english/features/pronunciation"
BBC_6MIN = "https://www.bbc.co.uk/learningenglish/english/features/6-minute-english"
BBC = "https://www.bbc.co.uk/learningenglish"
YOUGLISH = "https://youglish.com"
TED = "https://www.ted.com/talks"

MINUTES = {"A1-A2": 20, "B1-B2": 30, "B2-C1": 40}
GRAMMAR = {"A1-A2": f"{BC}/grammar/a1-a2", "B1-B2": f"{BC}/grammar/b1-b2", "B2-C1": f"{BC}/grammar/c1"}
SPEAKING = {"A1-A2": (f"{BC}/speaking/a1", f"{BC}/speaking/a2"), "B1-B2": (f"{BC}/speaking/b1", f"{BC}/speaking/b2"),
            "B2-C1": (f"{BC}/speaking/b2", f"{BC}/speaking/b2")}
STORY = {"A1-A2": ("A1", "A2"), "B1-B2": ("B1", "B2"), "B2-C1": ("B2", "B2")}


def _task(ar, en, link=None, ext=False):
    return {"ar": ar, "en": en, "link": link, "ext": ext}


def _weeks(level):
    s1, s2 = STORY[level]
    sp1, sp2 = SPEAKING[level]
    stories = lambda lv: f"{BC}/reading/{lv.lower()}"  # noqa: E731  (graded texts with exercises, British Council)
    club = url_for("events.index")
    if level == "A1-A2":
        return [
            ("أصوات الإنجليزية والتعارف", "Sounds and introductions", [
                _task("10 دقائق يوميًا: شاهدي صوتين من «أصوات الإنجليزية» وكرّريهما بصوت عالٍ.", "10 min a day: watch two videos from The Sounds of English and repeat aloud.", BBC_PRON, True),
                _task("3 دروس من Let's Learn English (المستوى 1)، مع جزء التدرّب على النطق.", "3 lessons of Let's Learn English (Level 1), including the pronunciation part.", VOA1, True),
                _task(f"اقرئي نصًا واحدًا من نصوص القراءة لمستوى {s1} بصوت عالٍ 3 مرات خلال الأسبوع.", f"Read one {s1} reading text aloud 3 times this week.", stories(s1), True),
                _task("احضري نادي الخميس، ويكفي أن تستمعي وتقولي جملة تعريف واحدة.", "Join the Thursday club: listen, and say one sentence about yourself.", club),
            ]),
            ("عبارات الحياة اليومية", "Everyday phrases", [
                _task("درسان من دروس المحادثة البريطانية لمستوى A1.", "Two British Council A1 speaking lessons.", sp1, True),
                _task("3 دروس جديدة من Let's Learn English.", "3 more lessons of Let's Learn English.", VOA1, True),
                _task("سجّلي تعريفًا بنفسكِ مدته دقيقة واحدة واحتفظي به.", "Record a one-minute self-introduction and keep it.", None),
                _task(f"نص قراءة جديد لمستوى {s1}: اقرئيه ثم لخّصيه في 3 جمل.", f"A new {s1} reading text: read it, then sum it up in 3 sentences.", stories(s1), True),
            ]),
            ("الشادوينق للحوارات القصيرة", "Shadowing short dialogues", [
                _task("10 دقائق يوميًا: كرّري حوار درس VOA مع المتحدثين في نفس الوقت.", "10 min a day: speak along with a VOA lesson dialogue.", VOA1, True),
                _task("5 كلمات يوميًا على YouGlish: اسمعيها من 3 متحدثين وقلّديها.", "5 words a day on YouGlish: hear 3 speakers and copy them.", YOUGLISH, True),
                _task("درس محادثة بريطاني لمستوى A2.", "A British Council A2 speaking lesson.", sp2, True),
                _task("في نادي الخميس قولي 3 جمل عن يومكِ.", "At the Thursday club, say 3 sentences about your day.", club),
            ]),
            ("مراجعة وقياس التقدّم", "Review and measure your progress", [
                _task("سجّلي تعريفكِ بنفسكِ مرة أخرى وقارنيه بتسجيل الأسبوع الثاني.", "Record your introduction again and compare it with week 2.", None),
                _task(f"نصّا قراءة من مستوى {s2}.", f"Two {s2} reading texts.", stories(s2), True),
                _task("احضري نادي الخميس وشاركي برأي قصير.", "Join the Thursday club and share a short opinion.", club),
            ]),
        ]
    if level == "B1-B2":
        return [
            ("الاستماع للمواضيع اليومية", "Listening to everyday topics", [
                _task("3 حلقات من 6 Minute English: استمعي مرة، ثم مع النص، ثم كرّري دقيقة منها.", "3 episodes of 6 Minute English: listen, then with the transcript, then shadow one minute.", BBC_6MIN, True),
                _task(f"نص قراءة لمستوى {s1}: اقرئيه بصوت عالٍ وسجّلي 5 عبارات جديدة.", f"A {s1} reading text: read it aloud and note 5 new phrases.", stories(s1), True),
                _task("احضري نادي الخميس واطرحي سؤالًا واحدًا على الأقل.", "Join the Thursday club and ask at least one question.", club),
            ]),
            ("الكلام الطبيعي والربط", "Natural speech and linking", [
                _task("حلقتان من ورشة Tim للنطق (الربط والحذف) مع التكرار.", "Two episodes of Tim's Pronunciation Workshop (linking, weak forms), repeating after Tim.", BBC_PRON, True),
                _task("درسان من دروس المحادثة البريطانية لمستوى B1.", "Two British Council B1 speaking lessons.", sp1, True),
                _task("سجّلي رأيكِ في موضوع الشهر لمدة دقيقتين.", "Record your opinion on the month's topic for two minutes.", None),
            ]),
            ("الشادوينق والعبارات", "Shadowing and phrases", [
                _task("10 دقائق يوميًا شادوينق على حلقة من 6 Minute English.", "10 min a day shadowing a 6 Minute English episode.", BBC_6MIN, True),
                _task("عبارتان يوميًا على YouGlish (مثل: to be honest, as far as I know).", "Two phrases a day on YouGlish (e.g. to be honest, as far as I know).", YOUGLISH, True),
                _task("في نادي الخميس استخدمي 3 عبارات من عباراتكِ الجديدة.", "At the Thursday club, use 3 of your new phrases.", club),
            ]),
            ("مراجعة وقياس التقدّم", "Review and measure your progress", [
                _task("سجّلي الموضوع نفسه مرة أخرى وقارني الطلاقة والنطق.", "Record the same topic again and compare fluency and pronunciation.", None),
                _task(f"نصّا قراءة من مستوى {s2}.", f"Two {s2} reading texts.", stories(s2), True),
                _task("درس محادثة بريطاني لمستوى B2.", "A British Council B2 speaking lesson.", sp2, True),
            ]),
        ]
    return [
        ("الطلاقة في المحاضرات والأخبار", "Fluency with talks and news", [
            _task("محاضرة TED قصيرة (5–8 دقائق): شغّلي الترجمة الإنجليزية وقلّدي جملة جملة.", "A short TED talk (5–8 min): turn on English subtitles and shadow it sentence by sentence.", TED, True),
            _task("برنامجان من BBC Learning English عن الأخبار أو العمل.", "Two BBC Learning English programmes on news or work.", BBC, True),
            _task(f"نص قراءة لمستوى {s1}: لخّصيه شفهيًا في دقيقة.", f"A {s1} reading text: summarise it aloud in one minute.", stories(s1), True),
        ]),
        ("التعبير عن الرأي بدقة", "Expressing opinions precisely", [
            _task("درسان من دروس المحادثة البريطانية لمستوى B2.", "Two British Council B2 speaking lessons.", sp1, True),
            _task("سجّلي حديثًا مدته 3 دقائق عن موضوع الشهر مع مثال من حياتكِ.", "Record a 3-minute talk on the month's topic with an example from your life.", None),
            _task("عبارات الربط على YouGlish: however, on the other hand, that said.", "Linking phrases on YouGlish: however, on the other hand, that said.", YOUGLISH, True),
        ]),
        ("النقاش والإقناع", "Discussion and persuasion", [
            _task("اكتبي 3 حجج مع و3 ضد موضوع الشهر، ثم قوليها دون قراءة.", "Write 3 arguments for and 3 against the month's topic, then say them without reading.", None),
            _task("أديري جزءًا من نقاش نادي الخميس أو اطرحي السؤال الافتتاحي.", "Lead part of the Thursday club discussion or ask the opening question.", club),
            _task("محاضرة TED ثانية للشادوينق مع التركيز على التنغيم.", "A second TED talk to shadow, focusing on intonation.", TED, True),
        ]),
        ("مراجعة وقياس التقدّم", "Review and measure your progress", [
            _task("سجّلي حديث الأسبوع الثاني مرة أخرى وقارني.", "Record the week 2 talk again and compare.", None),
            _task("حلقتان من BBC Learning English مع تدوين 10 عبارات متقدمة.", "Two BBC Learning English programmes; note 10 advanced phrases.", BBC, True),
        ]),
    ]


def build_plan(attempt):
    """Return the plan for this attempt: level, focus, daily minutes and four weeks of tasks."""
    level = attempt.confirmed_level or attempt.suggested_level or "A1-A2"
    if level not in MINUTES:
        level = "A1-A2"
    d = json.loads(attempt.details or "{}")
    recognised = bool(d.get("speech_recognised"))
    quiz, speak = attempt.quiz_score or 0, attempt.speaking_score or 0
    if d.get("v") == 2:                 # speaking-only test: her weakest part decides
        c = d.get("criteria") or {}
        weakest = min(c, key=c.get) if c else None
        focus = "balanced" if not c or max(c.values()) - c[weakest] < 12 else ("grammar" if weakest == "grammar" else "speaking")
    elif recognised and speak + 10 < quiz:
        focus = "speaking"
    elif recognised and quiz + 10 < speak:
        focus = "grammar"
    else:
        focus = "balanced"
    weeks = []
    for i, (t_ar, t_en, tasks) in enumerate(_weeks(level), start=1):
        tasks = list(tasks)
        if focus == "speaking":
            tasks.insert(0, _task("تركيزكِ: 10 دقائق يوميًا تكرار بصوت عالٍ (شادوينق) — الكلام أهم من القراءة الآن.",
                                  "Your focus: 10 min a day of shadowing out loud — speaking matters most right now.", YOUGLISH, True))
        elif focus == "grammar":
            tasks.insert(0, _task("تركيزكِ: 10 دقائق يوميًا قواعد بمستواكِ، ثم استخدمي القاعدة في جملتين منطوقتين.",
                                  "Your focus: 10 min a day of grammar at your level, then use it in two spoken sentences.", GRAMMAR[level], True))
        weeks.append({"n": i, "ar": t_ar, "en": t_en, "tasks": tasks})
    return {"level": level, "focus": focus, "minutes": MINUTES[level], "weeks": weeks, "confirmed": bool(attempt.confirmed_level)}
