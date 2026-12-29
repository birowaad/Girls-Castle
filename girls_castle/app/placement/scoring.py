"""Scoring the speaking test, on the CEFR scale (A1-C1).

The CEFR table for spoken language looks at range, accuracy, fluency, interaction and coherence; IELTS marks fluency and
coherence, vocabulary, grammar and pronunciation. This test gives an automatic estimate of five of these:

  fluency      how much she says in the time (words a minute, thinking time included)
  vocabulary   how many different words she uses, and the AI's reading of their range
  coherence    how ideas are joined and developed, and the AI's reading
  grammar      the AI's reading only: without it this part is left for the trainer
  repeat       how much of each sentence she could hear and say back (listening and clear speech)

Interaction cannot be seen in a recording, and pronunciation is only judged by the trainer, who confirms the level.

Kind on purpose: the best two of the three open answers count, a skipped question takes nothing away from them, small
slips in repeating are ignored, and GRACE points are added, so a member near a border gets the higher level.

Kind is not blind: how fast and how much she talks cannot lift her far above what the AI found in her words (score_test).
The borders were set with written samples (tests/placement_samples.py), not yet with trainers' marks of real members.
"""
import re
from difflib import SequenceMatcher

# The prompts of tests taken before the test had its own bank (only their result pages need them).
TASKS = [{"prompt": "Introduce yourself."}, {"prompt": "Describe the best day of your life."},
         {"prompt": "Social media: does it bring people closer or push them apart?"}]

CRITERIA = ("fluency", "vocabulary", "grammar", "coherence", "repeat")
SHARE = {"fluency": 30, "vocabulary": 20, "grammar": 15, "coherence": 15, "repeat": 20}
GRACE = 4
MIN_WORDS = 5              # fewer words than this in the whole test: nothing to judge, the trainer listens
MIN_AI_WORDS = 15
B1_TOP = 57
B2_TOP = 75                # counting words cannot show C1: that needs a reader (the AI) or the trainer
CEFR = (("C1", B2_TOP + 1), ("B2", B1_TOP + 1), ("B1", 40), ("A2", 20), ("A1", 0))
BAND_SCORE = ((1, 12), (2, 32), (3, 50), (4, 70), (5, 90))      # the AI's 1-5 (A1-C1) as points inside that level

LINKERS = {"and", "because", "however", "although", "though", "so", "but", "then", "first", "second", "after", "before", "also",
           "example", "when", "while", "therefore", "instead", "especially", "since", "opinion", "finally", "moreover",
           "if", "or", "until", "sometimes", "usually", "actually", "which", "who", "that's"}


def words_of(text):
    return re.findall(r"[a-z]+(?:'[a-z]+)?", (text or "").lower().replace("’", "'"))


def _curve(x, points):
    """Straight lines between (x, score) points; flat after the last one."""
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * max(0, x - x0) / (x1 - x0)
    return points[-1][1]


def measure(text, seconds):
    """What can be counted in one open answer. A few quick words are not fluent speech: at least 15 seconds count."""
    w = words_of(text)
    return {"words": len(w), "wpm": round(len(w) / max(int(seconds or 0), 15) * 60)}


# Contractions and their long forms are the same sentence; so are the recogniser's figures and spellings.
_SAME = (("n't", " not"), ("'m", " am"), ("'re", " are"), ("'ve", " have"), ("'ll", " will"), ("'s", " is"))


def match(said, sentence):
    """0-100: how much of the sentence she said back, in order. 85% is already the whole sentence: the rest is as
    likely to be the recogniser's mistake as hers."""
    def norm(x):
        x = (x or "").lower().replace("’", "'")
        for a, b in _SAME:
            x = x.replace(a, b)
        return re.findall(r"[a-z]+", x)
    want, have = norm(sentence), norm(said)
    if not want or not have:
        return 0
    hit = sum(b.size for b in SequenceMatcher(None, want, have, autojunk=False).get_matching_blocks()) / len(want)
    return 100 if hit >= .85 else round(hit * 100)


def score_test(items, ai=None):
    """items: [{"type", "lv", "transcript", "seconds", "prompt"}]; ai: {"vocabulary", "grammar", "coherence": 1-5} or
    None. Returns {"criteria": {name: 0-100}, "total", "cefr"} or None when there is too little speech to judge."""
    talks = [i for i in items if i["type"] != "repeat" and words_of(i["transcript"])]
    said = [i for i in items if i["type"] == "repeat" and words_of(i["transcript"])]
    if sum(len(words_of(i["transcript"])) for i in talks + said) < MIN_WORDS:
        return None
    out = {}
    if talks:
        best = sorted(talks, key=lambda i: len(words_of(i["transcript"])), reverse=True)[:2]
        n = [measure(i["transcript"], i["seconds"]) for i in best]
        tokens = [w for i in best for w in words_of(i["transcript"])]
        out["fluency"] = _curve(sum(m["wpm"] for m in n) / len(n), ((0, 0), (15, 12), (35, 25), (60, 42), (85, 60), (105, 82), (130, 92)))
        out["vocabulary"] = _curve(len(set(tokens)), ((0, 0), (8, 12), (20, 25), (40, 38), (70, 54), (90, 74), (110, 90)))
        joined = _curve(len(LINKERS & set(tokens)), ((0, 8), (1, 18), (2, 28), (4, 40), (7, 54), (10, 72), (13, 90)))
        length = _curve(len(tokens) / len(best), ((0, 0), (10, 18), (25, 34), (45, 50), (65, 68), (85, 90)))
        out["coherence"] = (joined + length) / 2
        for k in ("vocabulary", "coherence"):
            if ai and ai.get(k):
                out[k] = (out[k] + _curve(ai[k], BAND_SCORE)) / 2
        if ai and ai.get("grammar"):
            out["grammar"] = _curve(ai["grammar"], BAND_SCORE)
    if said:
        # One sentence of each level: all four said back is the top of the scale.
        out["repeat"] = _curve(sum(match(i["transcript"], i["prompt"]) / 100 for i in said), ((0, 0), (2, 46), (3, 72), (4, 92)))
    share = sum(SHARE[k] for k in out)
    total = min(100, round(sum(SHARE[k] * v for k, v in out.items()) / share) + GRACE)
    if not ai:
        total = min(total, B2_TOP)
    elif bands := [ai[k] for k in ("vocabulary", "grammar", "coherence") if ai.get(k)]:
        # Fast or long speech alone: B1 while the reader found less than B1, no C1 while it found less than a good B1.
        seen = sum(bands) / len(bands)
        total = min(total, B1_TOP if seen < 3 else B2_TOP if seen < 3.5 else 100)
    return {"criteria": {k: round(out[k]) for k in CRITERIA if k in out}, "total": total, "cefr": cefr_for(total)}


def cefr_for(total):
    return next(lv for lv, least in CEFR if total >= least)


def level_for(total):
    """The platform's three course levels."""
    if total >= 72:
        return "B2-C1"
    if total >= 40:
        return "B1-B2"
    return "A1-A2"


def feedback(criteria):
    """(strength, [one or two things to work on]) from {criterion: 0-100}. The second one is named only when it is
    nearly as weak as the first, so she is never handed a list of faults."""
    order = sorted(criteria, key=lambda k: criteria[k])
    if len(order) < 2:
        return None, order
    weak = order[:1] + [k for k in order[1:-1][:1] if criteria[k] - criteria[order[0]] <= 12]
    return order[-1], weak


# ---- trainer assessment ------------------------------------------------------------------------
RUBRIC = ("fluency", "pronunciation", "grammar", "vocabulary")  # each scored 1-5 by the trainer
# Weight of each part in the final score. The trainer's judgement counts most, because only a person can judge
# pronunciation. Without a transcript there is no automatic part.
WEIGHTS = {"quiz": 0, "auto_speaking": 40, "trainer": 60}
WEIGHTS_NO_TRANSCRIPT = {"quiz": 0, "auto_speaking": 0, "trainer": 100}
# Tests taken while the test still had written questions keep the weights they were taken with.
OLD_WEIGHTS = {"quiz": 30, "auto_speaking": 20, "trainer": 50}
OLD_WEIGHTS_NO_TRANSCRIPT = {"quiz": 40, "auto_speaking": 0, "trainer": 60}


def trainer_score(rubric):
    """rubric: {criterion: 1..5}. Returns 0-100 (all 5s = 100, all 1s = 20)."""
    vals = [int(rubric[c]) for c in RUBRIC]
    return round(sum(vals) / (5 * len(RUBRIC)) * 100)


def weights_for(details):
    """details: the attempt's saved JSON. Speaking-only tests carry "v": 2."""
    recognised = bool(details.get("speech_recognised"))
    if details.get("v") == 2:
        return WEIGHTS if recognised else WEIGHTS_NO_TRANSCRIPT
    return OLD_WEIGHTS if recognised else OLD_WEIGHTS_NO_TRANSCRIPT


def final_score(quiz, auto_speaking, trainer, w):
    return round((quiz * w["quiz"] + auto_speaking * w["auto_speaking"] + trainer * w["trainer"]) / 100)
