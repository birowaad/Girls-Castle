"""The questions of the two surveys and the one place where answers are checked.

"end"  = the end-of-course survey (SECTIONS).
"week" = the short one an admin opens while a batch is running (WEEK_SECTIONS, Abeer 2027-01-02): only the platform, how
         easy it is, learning through it and getting used to it. Nothing about the course or its content. Keys start with w_.

Texts are in the translations: cfb.q.<key>, and cfb.o.<key>.<option> for the choices. Change FORM_VERSION when a
question changes its meaning, so old answers can be told apart.

Answers travel as one dict: {"experience": "first", "before": 4, "gains": ["longer"], "parts": {"live": 5, ...}, ...}
"""
FORM_VERSION = 1

TEXT_MAX = 1500

# kind: one (one choice) | many (several choices) | scale (whole numbers min..max) | parts (one scale per part) | text
# alone: a choice that cannot be combined with others. when: shown only for these answers of another question.
SECTIONS = (
    ("about", (
        {"key": "experience", "kind": "one", "options": ("first", "again", "elsewhere"), "required": True},
        {"key": "goal", "kind": "one", "options": ("confidence", "extend", "words", "pronunciation", "habit", "other"), "required": True},
        {"key": "goal_other", "kind": "text", "when": ("goal", ("other",))},
    )),
    ("impact", (
        {"key": "before", "kind": "scale", "min": 1, "max": 10, "required": True},
        {"key": "after", "kind": "scale", "min": 1, "max": 10, "required": True},
        {"key": "gains", "kind": "many", "options": ("longer", "answer", "explain", "mic", "phrases", "none"), "alone": "none", "required": True},
    )),
    ("parts", (
        {"key": "parts", "kind": "parts", "options": ("partner", "daily", "live", "shadowing", "material", "support", "group"),
         "min": 1, "max": 5, "required": True},
        {"key": "best", "kind": "text"},
    )),
    ("hard", (
        {"key": "hard", "kind": "many", "options": ("week1", "shy", "many", "unclear", "time", "partner", "tech", "words", "pace", "none", "other"),
         "alone": "none", "required": True},
        {"key": "hard_other", "kind": "text", "when": ("hard", ("other",)), "required": True},
        {"key": "help", "kind": "one", "options": ("fast", "late", "no", "nothing"), "required": True},
        {"key": "help_text", "kind": "text", "when": ("help", ("late", "no"))},
        {"key": "change", "kind": "text", "required": True},
    )),
    ("next", (
        {"key": "needs", "kind": "many", "options": ("community", "level2", "pronunciation", "live", "alone", "other"), "alone": "alone", "required": True},
        {"key": "needs_other", "kind": "text", "when": ("needs", ("other",))},
        {"key": "nps", "kind": "scale", "min": 0, "max": 10, "required": True},
        {"key": "more", "kind": "text"},
    )),
)
QUESTIONS = {q["key"]: q for _, qs in SECTIONS for q in qs}
SECTION_OF = {q["key"]: name for name, qs in SECTIONS for q in qs}
PARTS = QUESTIONS["parts"]["options"]
# number printed beside each question, as in Abeer's form (question 1 is the batch, filled in by the platform)
NUMBERS = {"experience": "2", "goal": "3", "before": "4", "after": "5", "gains": "6", "parts": "7", "best": "8", "hard": "9",
           "help": "10", "help_text": "10ب", "change": "11", "needs": "12", "nps": "13", "more": "14"}
# difficulties the team itself can fix (technical or in how the course is organised): a repeated one raises an alert
FIXABLE = ("tech", "unclear", "many", "partner", "pace")


WEEK_SECTIONS = (
    ("w_use", (
        {"key": "w_device", "kind": "one", "options": ("android", "iphone", "computer", "tablet"), "required": True},
        {"key": "w_ease", "kind": "parts", "options": ("login", "tasks", "record", "rooms", "progress", "alerts", "help"),
         "min": 0, "max": 5, "required": True},       # 0 = she has not tried it: kept out of every average
        {"key": "w_trouble", "kind": "many", "options": ("slow", "sound", "send", "lost", "find", "alerts", "login", "other", "none"),
         "alone": "none", "required": True},
        {"key": "w_trouble_text", "kind": "text", "when": ("w_trouble", ("slow", "sound", "send", "lost", "find", "alerts", "login", "other"))},
    )),
    ("w_learn", (
        {"key": "w_start", "kind": "scale", "min": 1, "max": 10, "required": True},
        {"key": "w_now", "kind": "scale", "min": 1, "max": 10, "required": True},
        {"key": "w_online", "kind": "one", "options": ("easy", "habit", "hard", "other_way"), "required": True},
        {"key": "w_late", "kind": "many", "options": ("where", "reminder", "net", "record", "phone", "time", "none"), "alone": "none", "required": True},
    )),
    ("w_better", (
        {"key": "w_helped", "kind": "one", "options": ("fast", "late", "no", "nothing"), "required": True},
        {"key": "w_like", "kind": "text"},
        {"key": "w_change", "kind": "text", "required": True},
        {"key": "w_contact", "kind": "one", "options": ("yes", "no"), "required": True},
    )),
)
WEEK = {q["key"]: q for _, qs in WEEK_SECTIONS for q in qs}
WEEK_NUMBERS = {k: str(i) for i, k in enumerate((k for k in WEEK if k != "w_trouble_text"), 1)}
SECTION_OF.update({q["key"]: name for name, qs in WEEK_SECTIONS for q in qs})
EVERY = {**QUESTIONS, **WEEK}
FORMS = {"end": (SECTIONS, QUESTIONS, NUMBERS), "week": (WEEK_SECTIONS, WEEK, WEEK_NUMBERS)}


def applies(q, data):
    """A conditional question counts only while the answer that opens it is chosen."""
    if "when" not in q:
        return True
    key, values = q["when"]
    given = data.get(key)
    return bool(set(given if isinstance(given, list) else [given]) & set(values))


def _whole(raw, lo, hi):
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return n if lo <= n <= hi else None


def read(form, which="end"):
    """Her answers out of a posted form (a MultiDict). Anything that is not one of the choices is dropped."""
    data = {}
    for key, q in FORMS[which][1].items():
        if q["kind"] == "one":
            if form.get(key) in q["options"]:
                data[key] = form.get(key)
        elif q["kind"] == "many":
            chosen = [o for o in q["options"] if o in form.getlist(key)]
            if chosen:
                data[key] = chosen
        elif q["kind"] == "scale":
            n = _whole(form.get(key), q["min"], q["max"])
            if n is not None:
                data[key] = n
        elif q["kind"] == "parts":
            marks = {o: _whole(form.get(f"{key}.{o}"), q["min"], q["max"]) for o in q["options"]}
            marks = {o: n for o, n in marks.items() if n is not None}
            if marks:
                data[key] = marks
        else:
            text = (form.get(key) or "").strip()[:TEXT_MAX]
            if text:
                data[key] = text
    return data


def check(data, which="end"):
    """{question: translation key of the problem} for a survey about to be sent; empty = it can be sent."""
    errors = {}
    for key, q in FORMS[which][1].items():
        if not applies(q, data):
            continue
        value = data.get(key)
        if q["kind"] == "many" and value and q.get("alone") in value and len(value) > 1:
            errors[key] = "cfb.err_alone"
        elif q.get("required") and (value is None or value == [] or value == ""):
            errors[key] = "cfb.err_text" if q["kind"] == "text" else "cfb.err_choose"
        elif q["kind"] == "parts" and len(value or {}) < len(q["options"]):
            errors[key] = "cfb.err_parts"
    return errors


def final(data):
    """The answers that count: without the text of a conditional question whose condition no longer holds."""
    return {k: v for k, v in data.items() if applies(EVERY[k], data)}


def to_rows(data):
    """[(question, option, number, text)] as stored in CourseFeedbackAnswer."""
    rows = []
    for key, value in data.items():
        kind = EVERY[key]["kind"]
        if kind == "one":
            rows.append((key, value, None, None))
        elif kind == "many":
            rows += [(key, o, None, None) for o in value]
        elif kind == "scale":
            rows.append((key, "", value, None))
        elif kind == "parts":
            rows += [(key, o, n, None) for o, n in value.items()]
        else:
            rows.append((key, "", None, value))
    return rows


def from_rows(answers):
    """The same dict back from CourseFeedbackAnswer rows (a question removed later is skipped)."""
    data = {}
    for a in answers:
        kind = EVERY.get(a.question, {}).get("kind")
        if kind == "one":
            data[a.question] = a.option
        elif kind == "many":
            data.setdefault(a.question, []).append(a.option)
        elif kind == "scale":
            data[a.question] = a.number
        elif kind == "parts":
            data.setdefault(a.question, {})[a.option] = a.number
        elif kind == "text":
            data[a.question] = a.text
    return data
