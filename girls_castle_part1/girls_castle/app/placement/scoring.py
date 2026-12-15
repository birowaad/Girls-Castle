"""Placement test content and server-side scoring.

The speaking score is a rough automatic estimate from the transcript (length, pace, word variety,
linking words). It does not measure pronunciation or grammar; a trainer confirms the final level.
"""
import re

QUESTIONS = [
    {"lv": "A1", "w": 1, "q": "She ___ a teacher.", "o": ["is", "are", "am"], "a": 0,
     "ex_en": "Singular 'she' takes 'is'.", "ex_ar": "مع المفرد She نستخدم is."},
    {"lv": "A2", "w": 1, "q": "Yesterday I ___ to the market.", "o": ["go", "went", "gone"], "a": 1,
     "ex_en": "'Yesterday' needs the past simple: went.", "ex_ar": "Yesterday تدل على الماضي البسيط: went."},
    {"lv": "A2", "w": 1, "q": "How ___ sisters do you have?", "o": ["much", "many", "long"], "a": 1,
     "ex_en": "'Sisters' are countable: How many.", "ex_ar": "sisters معدودة: How many."},
    {"lv": "B1", "w": 2, "q": "If it rains, we ___ at home.", "o": ["stay", "will stay", "stayed"], "a": 1,
     "ex_en": "First conditional: If + present, will + verb.", "ex_ar": "الشرط الأول: If + مضارع، ثم will + الفعل."},
    {"lv": "B1", "w": 2, "q": "I've lived here ___ 2019.", "o": ["for", "since", "from"], "a": 1,
     "ex_en": "'Since' with a point in time; 'for' with a period.", "ex_ar": "since مع نقطة زمنية، وfor مع مدة."},
    {"lv": "B2", "w": 3, "q": "I wish I ___ more free time.", "o": ["have", "had", "will have"], "a": 1,
     "ex_en": "After 'I wish' (present) use the past: had.", "ex_ar": "بعد I wish للحاضر نستخدم الماضي: had."},
    {"lv": "B2", "w": 3, "q": "Despite ___ tired, she finished the talk.", "o": ["be", "being", "was"], "a": 1,
     "ex_en": "'Despite' is followed by a noun or -ing form.", "ex_ar": "بعد Despite يأتي اسم أو فعل بـ ing."},
    {"lv": "C1", "w": 4, "q": "Hardly ___ the meeting started when the power went out.", "o": ["had", "has", "did"], "a": 0,
     "ex_en": "Negative adverb first → inversion: Hardly had … when.", "ex_ar": "Hardly في أول الجملة تقلب الترتيب: Hardly had … when."},
]

TASKS = [
    {"lv": "A2", "target": 35, "prompt": "Introduce yourself.",
     "ar": "عرّفي بنفسك: اسمك، من أين أنتِ، وماذا تحبين أن تفعلي.", "en": "Your name, where you are from, and what you enjoy."},
    {"lv": "B1", "target": 55, "prompt": "Describe the best day of your life.",
     "ar": "صفي أجمل يوم في حياتك: ماذا حدث؟ ولماذا لا تنسينه؟", "en": "What happened, and why do you remember it?"},
    {"lv": "B2", "target": 75, "prompt": "Social media: does it bring people closer or push them apart?",
     "ar": "وسائل التواصل: هل تقرّب الناس أم تبعدهم؟ عبّري عن رأيك بالأسباب.", "en": "Give your opinion with reasons and an opposing view."},
]

LINKERS = {"because", "however", "although", "so", "but", "then", "first", "after", "also", "example", "when",
           "while", "therefore", "instead", "especially", "since", "opinion", "finally", "moreover"}


def score_quiz(answers):
    """answers: list of chosen option indexes (or None). Returns weighted % and correct count."""
    total = sum(q["w"] for q in QUESTIONS)
    got, correct = 0, 0
    for i, q in enumerate(QUESTIONS):
        if i < len(answers) and answers[i] == q["a"]:
            got += q["w"]
            correct += 1
    return round(got / total * 100), correct


def score_speaking(transcript, seconds, target):
    words = re.findall(r"[A-Za-z']+", transcript or "")
    n = len(words)
    seconds = max(int(seconds or 0), 1)
    wpm = round(n / seconds * 60)
    uniq = len({w.lower() for w in words}) / n if n else 0
    links = sum(1 for w in words if w.lower() in LINKERS)
    p_len, p_flu = min(n / target, 1), min(wpm / 110, 1)
    p_var, p_link = min(uniq / 0.7, 1), min(links / 4, 1)
    score = round(p_len * 35 + p_flu * 25 + p_var * 20 + p_link * 20) if n >= 3 else 0
    return {"score": score, "words": n, "wpm": wpm, "variety": round(uniq * 100), "links": links,
            "tips": [k for k, ok in (("tip.length", p_len >= .8), ("tip.fluency", p_flu >= .7),
                                     ("tip.links", p_link >= .5), ("tip.variety", p_var >= .75)) if not ok]}


def level_for(total):
    if total >= 72:
        return "B2-C1"
    if total >= 40:
        return "B1-B2"
    return "A1-A2"


# ---- trainer assessment ------------------------------------------------------------------------
RUBRIC = ("fluency", "pronunciation", "grammar", "vocabulary")  # each scored 1-5 by the trainer
# Weight of each part in the final score. The trainer's judgement counts most, because only a person
# can judge pronunciation and grammar. Without a transcript the automatic speaking part is skipped.
WEIGHTS = {"quiz": 30, "auto_speaking": 20, "trainer": 50}
WEIGHTS_NO_TRANSCRIPT = {"quiz": 40, "auto_speaking": 0, "trainer": 60}


def trainer_score(rubric):
    """rubric: {criterion: 1..5}. Returns 0-100 (all 5s = 100, all 1s = 20)."""
    vals = [int(rubric[c]) for c in RUBRIC]
    return round(sum(vals) / (5 * len(RUBRIC)) * 100)


def weights_for(recognised):
    return WEIGHTS if recognised else WEIGHTS_NO_TRANSCRIPT


def final_score(quiz, auto_speaking, trainer, recognised):
    w = weights_for(recognised)
    return round((quiz * w["quiz"] + auto_speaking * w["auto_speaking"] + trainer * w["trainer"]) / 100)
