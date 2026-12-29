"""What the speaking test asks. Four short steps, every answer spoken:

1. question   a warm-up about herself (up to 45 seconds)
2. picture    she says what she sees (up to 45 seconds)
3. repeat     she hears four sentences, each a little longer, and says them back (up to 15 seconds each)
4. talk       a story or an opinion (up to 60 seconds): the part that lets a stronger speaker show it

The first three follow the short voice tests learners know (question, picture, repeat); question / long turn /
discussion is also how the IELTS and Cambridge speaking tests are built, and repeating sentences of growing length is a
standard quick measure of spoken level. The pictures (static/images/placement) and the voice (static/audio/placement,
made by tools/placement_audio.py from the texts below) are ordinary files, so the test sounds the same on every phone.
"""
import random

PICTURE_ASK = "Look at the picture. What can you see, and what is happening?"


def _q(tid, prompt, ar, en, start):
    return {"id": tid, "type": "question", "lv": "A2", "max": 45, "prompt": prompt, "ar": ar, "en": en, "start": start}


def _p(tid, img, about, alt_ar, alt_en):
    return {"id": tid, "type": "picture", "lv": "A2-B1", "max": 45, "prompt": PICTURE_ASK, "img": img, "about": about,
            "alt_ar": alt_ar, "alt_en": alt_en, "start": "In this picture, I can see…",
            "ar": "من في الصورة؟ أين هم؟ ماذا يفعلون؟ وما رأيكِ في المكان؟",
            "en": "Who is there, where are they, what are they doing, and what do you think of the place?"}


def _r(tid, lv, say):
    return {"id": tid, "type": "repeat", "lv": lv, "max": 15, "prompt": say,
            "ar": "استمعي للجملة، ثم قوليها كما سمعتِها. قولي ما تتذكرينه، حتى لو لم تكتمل.",
            "en": "Listen, then say the sentence as you heard it. Say what you remember, even if it is not complete."}


def _t(tid, prompt, ar, en, start):
    return {"id": tid, "type": "talk", "lv": "B1-B2", "max": 60, "prompt": prompt, "ar": ar, "en": en, "start": start}


BANK = {
    "question": [
        _q("q1", "Tell me about yourself. What do you do, and what do you enjoy?",
           "عرّفي بنفسكِ: ماذا تعملين أو تدرسين؟ وماذا تحبين؟", "Your work or studies, and what you like.", "I am… and I really enjoy…"),
        _q("q2", "What does a normal day look like for you?",
           "صفي يومكِ المعتاد من الصباح إلى المساء.", "From the morning to the evening.", "I usually wake up at…"),
        _q("q3", "Tell me about your favourite food. When do you eat it?",
           "ما أكلتكِ المفضلة؟ من يطبخها؟ ومتى تأكلينها؟", "What is it, who cooks it, and when do you eat it?", "My favourite food is…"),
        _q("q4", "Tell me about the place where you live. What do you like about it?",
           "صفي المكان الذي تعيشين فيه: ماذا يوجد فيه؟ وماذا يعجبكِ؟", "What is there, and what do you like?", "I live in… and I like…"),
        _q("q5", "What do you like to do in your free time, and why?",
           "ماذا تحبين أن تفعلي في وقت فراغكِ؟ ولماذا؟", "What do you do, with whom, and why do you like it?", "In my free time, I like to…"),
    ],
    "picture": [
        _p("p1", "food-seller", "A woman in a dark blue headscarf stands behind a wooden counter with many large bowls of food and spoons, filling a small cup.",
           "امرأة ترتدي حجابًا أزرق خلف طاولة عليها أوعية طعام كبيرة", "A woman in a blue headscarf behind a table of large food bowls"),
        _p("p2", "cooking-together", "Three young women in headscarves and aprons cook together; steam rises from a big pot, and one smiles and makes a peace sign.",
           "ثلاث شابات يطبخن معًا والبخار يتصاعد من قدر كبير", "Three young women cooking together beside a big steaming pot"),
        _p("p3", "park-picnic", "A small group of people have a picnic on the grass under big green trees; two people ride bicycles on a path behind them.",
           "مجموعة تجلس على العشب تحت الأشجار ودراجتان في الخلف", "A group having a picnic under trees, with two cyclists behind"),
        _p("p4", "flower-stall", "A street flower stall on a sunny day with buckets of colourful flowers under a red cover; one person bends down to look and another holds up a flower.",
           "كشك زهور في الشارع وشخصان يختاران الزهور", "A street flower stall with two people choosing flowers"),
        _p("p5", "covered-market", "A bright indoor market with fruit and vegetables on both sides; people walk in the middle, and a woman walks with a child.",
           "سوق مغطى فيه خضار وفواكه على الجانبين وأشخاص يمشون", "An indoor market with fruit and vegetables on both sides"),
    ],
    "repeat": [
        _r("r-a1-1", "A1", "I drink tea every morning."),
        _r("r-a1-2", "A1", "My sister lives near me."),
        _r("r-a1-3", "A1", "We have a big family."),
        _r("r-a1-4", "A1", "She works in a school."),
        _r("r-a2-1", "A2", "Yesterday I visited my aunt after work."),
        _r("r-a2-2", "A2", "We are going to travel next summer."),
        _r("r-a2-3", "A2", "There is a small shop behind the hospital."),
        _r("r-a2-4", "A2", "She cooked dinner and I washed the dishes."),
        _r("r-b1-1", "B1", "If the weather is nice, we will have lunch in the garden."),
        _r("r-b1-2", "B1", "I have been learning English since I finished university."),
        _r("r-b1-3", "B1", "She told me that the meeting was moved to Thursday."),
        _r("r-b1-4", "B1", "I like working with people because every day is different."),
        _r("r-b2-1", "B2", "Although I was nervous at first, speaking in front of the group became easier every week."),
        _r("r-b2-2", "B2", "I wish I had started earlier, because learning a language takes more time than people think."),
        _r("r-b2-3", "B2", "The more you listen to different speakers, the easier it is to follow a real conversation."),
        _r("r-b2-4", "B2", "What surprised me most was how quickly the children had made friends at their new school."),
    ],
    "talk": [
        _t("t1", "Is it better to study alone or with friends? Tell me why.",
           "أيهما أفضل: الدراسة وحدكِ أم مع الصديقات؟ ولماذا؟ اذكري مثالًا.", "Which one, why, and an example.", "I think it is better to… because…"),
        _t("t2", "Tell me about a happy day you still remember.",
           "احكي عن يوم سعيد ما زلتِ تتذكرينه: ماذا حدث؟ ولماذا كان جميلًا؟", "What happened, and why was it special?", "One day I will never forget is…"),
        _t("t3", "Do phones and social media bring people closer, or push them apart?",
           "الهواتف ووسائل التواصل: هل تقرّب الناس أم تبعدهم؟ وما رأيكِ؟", "Your opinion, with a reason or an example.", "In my opinion,…"),
        _t("t4", "Is it better to work from home or in an office? Tell me why.",
           "العمل من المنزل أم من المكتب: أيهما أفضل؟ ولماذا؟", "Which one, for whom, and why?", "For me, working from home is…"),
        _t("t5", "Tell me about something you learned recently. Why was it useful?",
           "احكي عن شيء تعلّمتِه مؤخرًا: كيف تعلّمتِه؟ وكيف أفادكِ؟", "How did you learn it, and how did it help you?", "Recently, I learned how to…"),
    ],
}
STEPS = ("question", "picture", "repeat", "talk")
REPEAT_LEVELS = ("A1", "A2", "B1", "B2")
TASK_BY_ID = {t["id"]: t for pool in BANK.values() for t in pool}
MAX_TASKS = 3 + len(REPEAT_LEVELS)


def draw_tasks(avoid=(), rng=None):
    """A fresh set, avoiding what she had last time: a question, a picture, a sentence of each level, a talk."""
    rng = rng or random.SystemRandom()
    avoid = set(avoid or ())

    def pick(pool):
        return rng.choice([t for t in pool if t["id"] not in avoid] or pool)
    out = []
    for step in STEPS:
        if step == "repeat":
            out += [pick([t for t in BANK["repeat"] if t["lv"] == lv]) for lv in REPEAT_LEVELS]
        else:
            out.append(pick(BANK[step]))
    return out


def audio_name(task):
    """The spoken prompt's file in static/audio/placement (all pictures share one question)."""
    return "picture" if task["type"] == "picture" else task["id"]
