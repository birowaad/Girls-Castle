"""Tasks the platform checks by itself, "today's tasks" and her achievement level in a course.

Auto-checked questions
----------------------
Any lesson (usually a task) can carry short questions that the platform marks on its own. The trainer writes one
question per line in the lesson form:

    She ___ to school every day. | goes                 -> fill in the blank (one answer)
    I'm ___ tired. | so / very                          -> fill in the blank, several accepted answers
    Choose the correct word: He ___ a doctor. | *is | are | am   -> multiple choice, * marks the right one

The member answers, the platform marks it at once and keeps her best score. The lesson counts as done when the score
reaches the lesson's pass mark (60% unless the trainer sets another). She can try again as often as she likes.

Today's tasks
-------------
What opened today (Riyadh day) in a course, plus earlier lessons she has not finished yet.

Achievement level
-----------------
Her share of released lessons done in a course, her average score on checked questions, and a short label.
"""
import json
import re
import unicodedata
from datetime import timedelta

from ..models.base import utcnow

DEFAULT_PASS = 60
MAX_QUESTIONS = 40
LOCAL_OFFSET = timedelta(hours=3)     # Asia/Riyadh, the platform's day (Sudan is one hour behind)


# ---------------------------------------------------------------- questions
def parse_quiz(text):
    """[{"q": question, "kind": "choice"|"blank", "options": [...], "answers": [...]}], bad line numbers."""
    out, bad = [], []
    for n, line in enumerate((text or "").splitlines(), start=1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        q, rest = parts[0], [p for p in parts[1:] if p]
        if not q or not rest:
            bad.append(n)
            continue
        if len(rest) >= 2:            # multiple choice: exactly one option starts with *
            right = [o for o in rest if o.startswith("*")]
            if len(right) != 1:
                bad.append(n)
                continue
            options = [o.lstrip("*").strip() for o in rest]
            out.append({"q": q[:300], "kind": "choice", "options": [o[:120] for o in options],
                        "answers": [right[0].lstrip("*").strip()[:120]]})
        else:
            answers = [a.strip() for a in rest[0].lstrip("*").split("/") if a.strip()]
            if not answers:
                bad.append(n)
                continue
            out.append({"q": q[:300], "kind": "blank", "options": [], "answers": [a[:120] for a in answers]})
        if len(out) >= MAX_QUESTIONS:
            break
    return out, bad


def normalize(s):
    """Compare answers kindly: case, extra spaces, curly quotes and final punctuation do not count."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("`", "'")
    s = re.sub(r"[.,!?;:\"]+", " ", s)
    return " ".join(s.split())


def grade(questions, answers):
    """answers: {index: text}. Returns {"score": 0-100, "right": n, "total": n, "marks": [bool, ...]}."""
    marks = []
    for i, q in enumerate(questions):
        given = normalize(answers.get(i, ""))
        marks.append(bool(given) and given in {normalize(a) for a in q["answers"]})
    total = len(questions)
    right = sum(marks)
    return {"score": round(right / total * 100) if total else 0, "right": right, "total": total, "marks": marks}


def pass_mark(lesson):
    return lesson.pass_pct if lesson.pass_pct else DEFAULT_PASS


def lesson_questions(lesson):
    return parse_quiz(lesson.quiz)[0] if lesson.quiz else []


def saved_answers(prog):
    try:
        return {int(k): v for k, v in json.loads(prog.answers or "{}").items()}
    except (ValueError, AttributeError):
        return {}


def progress_row(user_id, lesson_id):
    """Her progress row for a lesson, made when there is none, locked until the commit. Two requests can arrive together
    ("started" and "completed" from the video, a double tap, the background check): the second one finds the first
    one's row instead of failing and losing what it came to save."""
    from sqlalchemy.exc import IntegrityError
    from ..extensions import db
    from ..models import LessonProgress
    q = LessonProgress.query.filter_by(user_id=user_id, lesson_id=lesson_id).populate_existing().with_for_update()
    prog = q.first()
    if prog is None:
        try:
            with db.session.begin_nested():
                prog = LessonProgress(user_id=user_id, lesson_id=lesson_id, status="started", watched_seconds=0)
                db.session.add(prog)
        except IntegrityError:
            prog = q.first()
    return prog


# ---------------------------------------------------------------- today's tasks
def local_day(dt):
    return (dt + LOCAL_OFFSET).date()


def todays_tasks(lessons, status, now=None):
    """lessons: released lessons of a course in order; status: {lesson_id: "started"|"completed"}.
    Returns {"today": [lessons opened today], "late": [earlier lessons not done], "done_today": n}."""
    today = local_day(now or utcnow())
    opened_today = [ls for ls in lessons if ls.publish_at and local_day(ls.publish_at) == today]
    late = [ls for ls in lessons if ls not in opened_today and status.get(ls.id) != "completed"]
    return {"today": opened_today, "late": late[:8], "late_n": len(late),
            "done_today": sum(1 for ls in opened_today if status.get(ls.id) == "completed")}


# ---------------------------------------------------------------- achievement level
LEVELS = ((100, "done"), (75, "close"), (40, "middle"), (1, "started"), (0, "new"))


def achievement(user_id, program, p=None):
    """Her achievement in one course: {"pct", "done", "total", "avg_score", "checked", "level"}."""
    from ..models import LessonProgress
    from .routes import course_progress
    p = p or course_progress(user_id, program)
    ids = [ls.id for m in program.modules for ls in m.lessons if ls.is_released() and ls.quiz]
    scores = [r.score for r in LessonProgress.query.filter(LessonProgress.user_id == user_id,
                                                           LessonProgress.lesson_id.in_(ids or [0]),
                                                           LessonProgress.score.isnot(None))]
    marks = [r.teacher_score for r in LessonProgress.query.filter(
        LessonProgress.user_id == user_id, LessonProgress.teacher_score.isnot(None),
        LessonProgress.lesson_id.in_([ls.id for m in program.modules for ls in m.lessons] or [0]))]
    level = next(code for floor, code in LEVELS if p["pct"] >= floor)
    return {"pct": p["pct"], "done": p["done"], "total": p["total"], "level": level,
            "avg_score": round(sum(scores) / len(scores)) if scores else None, "checked": len(scores),
            "teacher_avg": round(sum(marks) / len(marks)) if marks else None, "marked": len(marks)}
