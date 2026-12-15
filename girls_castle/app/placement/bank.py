"""Placement question bank: original items written in the styles used by international tests
(British Council, EF SET, Cambridge): grammar gap-fill, vocabulary and collocation, choosing the best reply in a
conversation, short reading, short listening (read aloud by the browser's voice) and spotting the correct sentence.

Every attempt draws a fresh mix across CEFR levels A1–C1, so a member who retakes the test meets different
questions. All items are original to Girls' Castle (no copied exam material)."""
import random

# type: gap · vocab · reply · read · listen · correct
# ctx = text shown above a reading question · say = text read aloud for a listening question (never shown first)
BANK = [
    # ---------------- A1 ----------------
    {"id": "a1g1", "lv": "A1", "type": "gap", "q": "My sisters ___ at home now.", "o": ["is", "are", "am"], "a": 1,
     "ex_en": "Plural subject 'my sisters' takes 'are'.", "ex_ar": "الفاعل جمع (my sisters) فنستخدم are."},
    {"id": "a1g2", "lv": "A1", "type": "gap", "q": "___ you like tea?", "o": ["Do", "Does", "Are"], "a": 0,
     "ex_en": "Questions with 'you' in the present simple start with 'Do'.", "ex_ar": "السؤال مع you في المضارع البسيط يبدأ بـ Do."},
    {"id": "a1g3", "lv": "A1", "type": "gap", "q": "There ___ a big window in my room.", "o": ["are", "is", "be"], "a": 1,
     "ex_en": "'There is' + one thing.", "ex_ar": "There is مع الشيء المفرد."},
    {"id": "a1v1", "lv": "A1", "type": "vocab", "q": "The opposite of 'cold' is ___.", "o": ["hot", "tall", "quiet"], "a": 0,
     "ex_en": "Cold ↔ hot.", "ex_ar": "عكس cold هو hot."},
    {"id": "a1v2", "lv": "A1", "type": "vocab", "q": "My mother's sister is my ___.", "o": ["cousin", "aunt", "niece"], "a": 1,
     "ex_en": "Your mother's or father's sister is your aunt.", "ex_ar": "أخت الأم أو الأب هي aunt (خالة/عمة)."},
    {"id": "a1r1", "lv": "A1", "type": "reply", "q": "— How are you today?\n— ___", "o": ["I'm fine, thanks.", "I'm twenty.", "Yes, I am."], "a": 0,
     "ex_en": "'How are you?' asks about your health or mood.", "ex_ar": "How are you سؤال عن الحال، والرد: I'm fine, thanks."},
    {"id": "a1l1", "lv": "A1", "type": "listen", "say": "Hi, I'm Lina. I'm from Khartoum and I have two brothers.",
     "q": "How many brothers does Lina have?", "o": ["One", "Two", "Three"], "a": 1,
     "ex_en": "She says: 'I have two brothers.'", "ex_ar": "قالت: I have two brothers."},
    {"id": "a1c1", "lv": "A1", "type": "correct", "q": "Which sentence is correct?",
     "o": ["She have a car.", "She has a car.", "She haves a car."], "a": 1,
     "ex_en": "He/she/it + has.", "ex_ar": "مع he/she/it نستخدم has."},
    # ---------------- A2 ----------------
    {"id": "a2g1", "lv": "A2", "type": "gap", "q": "Yesterday I ___ my grandmother.", "o": ["visit", "visited", "visiting"], "a": 1,
     "ex_en": "'Yesterday' needs the past simple.", "ex_ar": "Yesterday تحتاج الماضي البسيط: visited."},
    {"id": "a2g2", "lv": "A2", "type": "gap", "q": "How ___ sugar do you want?", "o": ["many", "much", "long"], "a": 1,
     "ex_en": "Sugar is uncountable: how much.", "ex_ar": "sugar غير معدود: How much."},
    {"id": "a2g3", "lv": "A2", "type": "gap", "q": "This bag is ___ than that one.", "o": ["more cheap", "cheaper", "cheapest"], "a": 1,
     "ex_en": "Short adjective + -er for comparing two things.", "ex_ar": "للمقارنة بين شيئين نضيف er للصفة القصيرة: cheaper."},
    {"id": "a2g4", "lv": "A2", "type": "gap", "q": "Look! It ___ outside.", "o": ["rains", "is raining", "rained"], "a": 1,
     "ex_en": "'Look!' shows something happening now: present continuous.", "ex_ar": "Look! تدل على شيء يحدث الآن: المضارع المستمر."},
    {"id": "a2v1", "lv": "A2", "type": "vocab", "q": "I need to ___ an appointment with the doctor.", "o": ["do", "make", "take"], "a": 1,
     "ex_en": "We say 'make an appointment'.", "ex_ar": "نقول make an appointment."},
    {"id": "a2v2", "lv": "A2", "type": "vocab", "q": "You can buy medicine at the ___.", "o": ["bakery", "pharmacy", "library"], "a": 1,
     "ex_en": "A pharmacy sells medicine.", "ex_ar": "الصيدلية pharmacy تبيع الدواء."},
    {"id": "a2r1", "lv": "A2", "type": "reply", "q": "— Would you like some coffee?\n— ___", "o": ["Yes, I would like.", "Yes, please.", "Yes, I like."], "a": 1,
     "ex_en": "A polite yes to an offer is 'Yes, please.'", "ex_ar": "الرد المهذب على العرض: Yes, please."},
    {"id": "a2r2", "lv": "A2", "type": "reply", "q": "— Sorry I'm late!\n— ___", "o": ["You're welcome.", "Don't worry about it.", "Nice to meet you."], "a": 1,
     "ex_en": "We accept an apology with 'Don't worry (about it).'", "ex_ar": "نقبل الاعتذار بقول Don't worry about it."},
    {"id": "a2d1", "lv": "A2", "type": "read",
     "ctx": "Notice: The library is closed on Friday. On Saturday it opens at 10 a.m. instead of 8 a.m.",
     "q": "When can you go to the library on Saturday?", "o": ["From 8 a.m.", "From 10 a.m.", "It is closed."], "a": 1,
     "ex_en": "'On Saturday it opens at 10 a.m.'", "ex_ar": "النص: يوم السبت تفتح الساعة 10 صباحًا."},
    {"id": "a2l1", "lv": "A2", "type": "listen", "say": "The English class starts at half past six, but please come ten minutes early.",
     "q": "What time should you arrive?", "o": ["6:20", "6:30", "6:40"], "a": 0,
     "ex_en": "Half past six (6:30) minus ten minutes = 6:20.", "ex_ar": "الدرس 6:30 والمطلوب الحضور قبل 10 دقائق: 6:20."},
    # ---------------- B1 ----------------
    {"id": "b1g1", "lv": "B1", "type": "gap", "q": "If I ___ time tomorrow, I'll call you.", "o": ["have", "will have", "had"], "a": 0,
     "ex_en": "First conditional: if + present, will + verb.", "ex_ar": "الشرط الأول: If + مضارع، ثم will."},
    {"id": "b1g2", "lv": "B1", "type": "gap", "q": "I've known her ___ ten years.", "o": ["since", "for", "during"], "a": 1,
     "ex_en": "'For' + a period of time.", "ex_ar": "for مع المدة الزمنية."},
    {"id": "b1g3", "lv": "B1", "type": "gap", "q": "The cake ___ by my daughter.", "o": ["made", "was made", "has make"], "a": 1,
     "ex_en": "Passive: was/were + past participle.", "ex_ar": "المبني للمجهول: was + التصريف الثالث."},
    {"id": "b1g4", "lv": "B1", "type": "gap", "q": "She asked me where ___.", "o": ["do I live", "I lived", "did I live"], "a": 1,
     "ex_en": "Reported questions use statement word order.", "ex_ar": "السؤال المنقول يأخذ ترتيب الجملة الخبرية: where I lived."},
    {"id": "b1v1", "lv": "B1", "type": "vocab", "q": "Could you ___ me a favour?", "o": ["make", "do", "give"], "a": 1,
     "ex_en": "We say 'do someone a favour'.", "ex_ar": "نقول do me a favour."},
    {"id": "b1v2", "lv": "B1", "type": "vocab", "q": "I'm looking ___ to the weekend.", "o": ["for", "forward", "after"], "a": 1,
     "ex_en": "'Look forward to' = wait happily for something.", "ex_ar": "look forward to تعني أنتظر بشوق."},
    {"id": "b1r1", "lv": "B1", "type": "reply", "q": "— I failed my driving test again.\n— ___", "o": ["Congratulations!", "Oh no, better luck next time.", "That's a good idea."], "a": 1,
     "ex_en": "We show sympathy: 'Better luck next time.'", "ex_ar": "نواسي بقول Better luck next time."},
    {"id": "b1d1", "lv": "B1", "type": "read",
     "ctx": "Amna wanted to study medicine, but the fees were too high. She trained as a nurse instead, and today she runs a small clinic in her town.",
     "q": "Why didn't Amna study medicine?", "o": ["She didn't like it.", "It was too expensive.", "Her town had no clinic."], "a": 1,
     "ex_en": "'The fees were too high.'", "ex_ar": "النص: الرسوم كانت مرتفعة جدًا."},
    {"id": "b1l1", "lv": "B1", "type": "listen", "say": "I was going to take the bus, but it was so crowded that I decided to walk instead.",
     "q": "How did the speaker travel?", "o": ["By bus", "On foot", "By taxi"], "a": 1,
     "ex_en": "'I decided to walk' = on foot.", "ex_ar": "قالت إنها قررت المشي: on foot."},
    {"id": "b1c1", "lv": "B1", "type": "correct", "q": "Which sentence is correct?",
     "o": ["I am agree with you.", "I agree with you.", "I am agreeing with you."], "a": 1,
     "ex_en": "'Agree' is a verb: I agree (not 'I am agree').", "ex_ar": "agree فعل، فنقول I agree وليس I am agree."},
    # ---------------- B2 ----------------
    {"id": "b2g1", "lv": "B2", "type": "gap", "q": "I wish I ___ more confident when I speak.", "o": ["am", "were", "will be"], "a": 1,
     "ex_en": "'I wish' about the present takes the past (were).", "ex_ar": "I wish للحاضر يأخذ الماضي: were."},
    {"id": "b2g2", "lv": "B2", "type": "gap", "q": "Despite ___ tired, she finished the presentation.", "o": ["she was", "being", "be"], "a": 1,
     "ex_en": "'Despite' + noun or -ing.", "ex_ar": "Despite يتبعها اسم أو فعل بـ ing."},
    {"id": "b2g3", "lv": "B2", "type": "gap", "q": "By the time we arrived, the film ___.", "o": ["already started", "had already started", "has already started"], "a": 1,
     "ex_en": "An earlier past action: past perfect.", "ex_ar": "حدث سبق حدثًا ماضيًا: الماضي التام had started."},
    {"id": "b2g4", "lv": "B2", "type": "gap", "q": "You ___ have told me — I would have helped!", "o": ["should", "must", "can"], "a": 0,
     "ex_en": "'Should have' = it was the right thing, but you didn't do it.", "ex_ar": "should have تعني كان ينبغي (ولم يحدث)."},
    {"id": "b2v1", "lv": "B2", "type": "vocab", "q": "The meeting was ___ off because the manager was ill.", "o": ["called", "put", "taken"], "a": 0,
     "ex_en": "'Call off' = cancel.", "ex_ar": "call off تعني ألغى."},
    {"id": "b2v2", "lv": "B2", "type": "vocab", "q": "She made a ___ effort to improve her pronunciation.", "o": ["strong", "conscious", "heavy"], "a": 1,
     "ex_en": "Collocation: 'a conscious effort'.", "ex_ar": "التلازم اللفظي الصحيح: a conscious effort."},
    {"id": "b2r1", "lv": "B2", "type": "reply", "q": "— Do you mind if I open the window?\n— ___", "o": ["Yes, of course.", "Not at all, go ahead.", "No, I mind."], "a": 1,
     "ex_en": "'Do you mind…?' — 'Not at all' means you agree.", "ex_ar": "Do you mind؟ والرد بالموافقة: Not at all."},
    {"id": "b2d1", "lv": "B2", "type": "read",
     "ctx": "Many learners believe they must understand every word before they speak. In fact, fluent speakers constantly guess meaning from context and keep the conversation going.",
     "q": "What is the writer's main point?", "o": ["Learn every word before speaking.", "Guessing from context helps you keep talking.", "Fluent speakers rarely make mistakes."], "a": 1,
     "ex_en": "The text says fluent speakers guess from context and keep going.", "ex_ar": "الفكرة: المتحدثون الطليقون يخمّنون المعنى ويستمرون في الكلام."},
    {"id": "b2l1", "lv": "B2", "type": "listen", "say": "Honestly, the course wasn't what I expected. I thought it would be easy, but it turned out to be really demanding — in a good way.",
     "q": "How does the speaker feel about the course?", "o": ["It was easy and boring.", "It was hard but she liked it.", "She wants to leave it."], "a": 1,
     "ex_en": "'Really demanding — in a good way.'", "ex_ar": "قالت إنه صعب لكن بطريقة جيدة."},
    {"id": "b2c1", "lv": "B2", "type": "correct", "q": "Which sentence is correct?",
     "o": ["I'm used to wake up early.", "I'm used to waking up early.", "I use to waking up early."], "a": 1,
     "ex_en": "'Be used to' + -ing = be familiar with.", "ex_ar": "be used to يتبعها فعل بـ ing."},
    # ---------------- C1 ----------------
    {"id": "c1g1", "lv": "C1", "type": "gap", "q": "Hardly ___ the meeting started when the power went out.", "o": ["had", "has", "did"], "a": 0,
     "ex_en": "Negative adverb first → inversion: Hardly had … when.", "ex_ar": "Hardly في البداية تقلب الترتيب: Hardly had … when."},
    {"id": "c1g2", "lv": "C1", "type": "gap", "q": "___ I known about the traffic, I would have left earlier.", "o": ["If", "Had", "Should"], "a": 1,
     "ex_en": "Inverted third conditional: Had I known…", "ex_ar": "شرط ثالث مقلوب: Had I known."},
    {"id": "c1g3", "lv": "C1", "type": "gap", "q": "It's high time we ___ a decision.", "o": ["make", "made", "will make"], "a": 1,
     "ex_en": "'It's high time' + past simple.", "ex_ar": "It's high time يتبعها الماضي البسيط."},
    {"id": "c1v1", "lv": "C1", "type": "vocab", "q": "Her argument didn't ___ water; the figures were wrong.", "o": ["hold", "keep", "carry"], "a": 0,
     "ex_en": "Idiom: 'hold water' = be convincing.", "ex_ar": "التعبير hold water يعني أن الحجة مقنعة."},
    {"id": "c1v2", "lv": "C1", "type": "vocab", "q": "The new policy had far-___ consequences.", "o": ["going", "reaching", "coming"], "a": 1,
     "ex_en": "Collocation: 'far-reaching consequences'.", "ex_ar": "التلازم الصحيح: far-reaching consequences."},
    {"id": "c1r1", "lv": "C1", "type": "reply", "q": "— I'm not sure the plan will work.\n— ___", "o": ["I take your point, but it's worth a try.", "Yes, I'm agree.", "No problem, thank you."], "a": 0,
     "ex_en": "'I take your point, but…' politely accepts and then disagrees.", "ex_ar": "I take your point, but… طريقة مهذبة لقبول الرأي ثم الاعتراض."},
    {"id": "c1d1", "lv": "C1", "type": "read",
     "ctx": "While remote work has broadened access to jobs, it has also blurred the line between home and office, leaving many employees feeling that they are never truly off duty.",
     "q": "Which statement best reflects the text?", "o": ["Remote work has only advantages.", "Remote work brings opportunities but also pressure.", "Most employees prefer the office."], "a": 1,
     "ex_en": "'Broadened access' (positive) but 'never truly off duty' (negative).", "ex_ar": "النص يذكر فائدة (فرص أوسع) وضغطًا (لا راحة حقيقية)."},
    {"id": "c1l1", "lv": "C1", "type": "listen", "say": "I'd hardly call it a success. We hit our targets, granted, but at the cost of burning out half the team.",
     "q": "What is the speaker's view?", "o": ["The project was a complete success.", "The results came at too high a price.", "The team missed its targets."], "a": 1,
     "ex_en": "Targets were hit, 'but at the cost of burning out half the team'.", "ex_ar": "حققوا الأهداف لكن بثمن مرتفع: إرهاق نصف الفريق."},
]

WEIGHT = {"A1": 1, "A2": 1, "B1": 2, "B2": 3, "C1": 4}
FORM = [("A1", 2), ("A2", 3), ("B1", 3), ("B2", 2), ("C1", 2)]   # 12 questions per attempt
BY_ID = {q["id"]: q for q in BANK}

# Speaking tasks, in the style of interview tests (IELTS/Cambridge parts 1–3): one from each pool per attempt.
TASK_BANK = {
    "A2": [
        {"id": "t-a2-1", "lv": "A2", "target": 35, "prompt": "Introduce yourself.",
         "ar": "عرّفي بنفسك: اسمك، من أين أنتِ، وماذا تحبين أن تفعلي.", "en": "Your name, where you are from, and what you enjoy."},
        {"id": "t-a2-2", "lv": "A2", "target": 35, "prompt": "Describe your typical day.",
         "ar": "صفي يومكِ المعتاد من الصباح إلى المساء.", "en": "Talk about your day from morning to evening."},
        {"id": "t-a2-3", "lv": "A2", "target": 35, "prompt": "Talk about your favourite food.",
         "ar": "ما أكلتكِ المفضلة؟ ومن يطبخها؟ ومتى تأكلينها؟", "en": "What is it, who cooks it, and when do you eat it?"},
        {"id": "t-a2-4", "lv": "A2", "target": 35, "prompt": "Describe your home town.",
         "ar": "صفي مدينتكِ: أين هي؟ وماذا يوجد فيها؟", "en": "Where is it, and what can people do there?"},
    ],
    "B1": [
        {"id": "t-b1-1", "lv": "B1", "target": 55, "prompt": "Describe the best day of your life.",
         "ar": "صفي أجمل يوم في حياتك: ماذا حدث؟ ولماذا لا تنسينه؟", "en": "What happened, and why do you remember it?"},
        {"id": "t-b1-2", "lv": "B1", "target": 55, "prompt": "Talk about a person who has influenced you.",
         "ar": "تحدّثي عن شخص أثّر فيكِ: من هو؟ وكيف غيّركِ؟", "en": "Who is she or he, and how did they change you?"},
        {"id": "t-b1-3", "lv": "B1", "target": 55, "prompt": "Describe a skill you would like to learn.",
         "ar": "ما المهارة التي تتمنين تعلّمها؟ ولماذا؟ وكيف ستتعلمينها؟", "en": "Which skill, why, and how will you learn it?"},
        {"id": "t-b1-4", "lv": "B1", "target": 55, "prompt": "Tell me about a difficult situation you solved.",
         "ar": "احكي عن موقف صعب واجهتِه وكيف تصرّفتِ.", "en": "What was the problem and what did you do?"},
    ],
    "B2": [
        {"id": "t-b2-1", "lv": "B2", "target": 75, "prompt": "Social media: does it bring people closer or push them apart?",
         "ar": "وسائل التواصل: هل تقرّب الناس أم تبعدهم؟ عبّري عن رأيك بالأسباب.", "en": "Give your opinion with reasons and an opposing view."},
        {"id": "t-b2-2", "lv": "B2", "target": 75, "prompt": "Should university education be free for everyone?",
         "ar": "هل يجب أن يكون التعليم الجامعي مجانيًا للجميع؟ ناقشي الجانبين.", "en": "Discuss both sides and give your view."},
        {"id": "t-b2-3", "lv": "B2", "target": 75, "prompt": "Is it better to work from home or in an office?",
         "ar": "العمل من المنزل أم من المكتب: أيهما أفضل؟ ولمن؟", "en": "Which is better, and for whom? Give examples."},
        {"id": "t-b2-4", "lv": "B2", "target": 75, "prompt": "How can technology help women learn new skills?",
         "ar": "كيف يمكن للتقنية أن تساعد النساء على تعلّم مهارات جديدة؟", "en": "Give examples, benefits and possible problems."},
    ],
}
TASK_BY_ID = {t["id"]: t for pool in TASK_BANK.values() for t in pool}


def draw_form(avoid=(), rng=None):
    """Pick a fresh set of questions: per level, prefer items she has not seen and a mix of question types.
    Options are shuffled. Returns the served list as [[question_id, option_order], ...]."""
    rng = rng or random.SystemRandom()
    avoid = set(avoid or ())
    served = []
    for lv, n in FORM:
        pool = [q for q in BANK if q["lv"] == lv]
        fresh = [q for q in pool if q["id"] not in avoid]
        rng.shuffle(fresh)
        seen = [q for q in pool if q["id"] in avoid]
        rng.shuffle(seen)
        picked, types = [], set()
        for q in fresh + seen:                       # first pass: one of each type
            if len(picked) < n and q["type"] not in types:
                picked.append(q); types.add(q["type"])
        for q in fresh + seen:                       # fill up if needed
            if len(picked) < n and q not in picked:
                picked.append(q)
        for q in picked:
            order = list(range(len(q["o"])))
            rng.shuffle(order)
            served.append([q["id"], order])
    return served


def draw_tasks(avoid=(), rng=None):
    rng = rng or random.SystemRandom()
    out = []
    for lv in ("A2", "B1", "B2"):
        pool = [t for t in TASK_BANK[lv] if t["id"] not in set(avoid or ())] or TASK_BANK[lv]
        out.append(rng.choice(pool)["id"])
    return out


def client_questions(served):
    """What the browser receives: options in the served order; the reading text; the listening script."""
    out = []
    for qid, order in served:
        q = BY_ID[qid]
        item = {"id": qid, "lv": q["lv"], "type": q["type"], "q": q["q"], "o": [q["o"][i] for i in order],
                "a": order.index(q["a"]), "ex_en": q["ex_en"], "ex_ar": q["ex_ar"]}
        if q.get("ctx"):
            item["ctx"] = q["ctx"]
        if q.get("say"):
            item["say"] = q["say"]
        out.append(item)
    return out


def score_served(served, answers):
    """answers[i] is the option index the member chose in the served order. Returns (percent, correct, total)."""
    total = got = correct = 0
    for i, (qid, order) in enumerate(served):
        q = BY_ID.get(qid)
        if not q:
            continue
        w = WEIGHT[q["lv"]]
        total += w
        if i < len(answers) and isinstance(answers[i], int) and 0 <= answers[i] < len(order) and order[answers[i]] == q["a"]:
            got += w
            correct += 1
    return (round(got / total * 100) if total else 0), correct, len(served)
