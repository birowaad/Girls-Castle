"""Admin > Content > Question wheel: the topics' schedule (weekly, or twice a week), the questions, and the size of the
small rooms (rules in app/wheel/service.py)."""
from datetime import date, timedelta

from flask import abort, flash, redirect, render_template, request, url_for

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import get_locale, translate as t
from ..models import QuestionTopic, TopicSlot, WheelQuestion, SUPER_ADMIN, ADMIN
from ..wheel import service as svc
from ..wheel.bank import KINDS, LEVELS
from .routes import bp, _confirm

STAFF = (SUPER_ADMIN, ADMIN)
MAX_WEEKS = 12


def _say(ar, en):
    return ar if get_locale() == "ar" else en


def _day(name):
    try:
        return date.fromisoformat(request.form.get(name, ""))
    except ValueError:
        return None


@bp.route("/questions", methods=["GET", "POST"])
@role_required(*STAFF)
def wheel():
    svc.load_bank()
    if request.method == "POST":
        _confirm()
        f, action = request.form, request.form.get("action")
        back = redirect(url_for("admin.wheel"))
        if action == "slot":
            day, topic = _day("starts_on"), db.session.get(QuestionTopic, f.get("topic_id", type=int) or 0)
            now = svc.current_slot()
            if day is None or topic is None:
                flash(_say("اختاري الموضوع وتاريخ بدايته.", "Choose the topic and its start date."), "error")
                return back
            if day < svc.today() and not (now and day == now.starts_on):
                flash(_say("اختاري اليوم أو تاريخًا قادمًا.", "Choose today or a coming date."), "error")
                return back
            if not svc.ready(topic):
                flash(_say("أضيفي لهذا الموضوع سؤالًا سهلًا ومتوسطًا وصعبًا على الأقل، ثم جدوليه.",
                           "Give this topic at least one easy, one medium and one hard question first."), "error")
                return back
            svc.set_slot(day, topic)
            flash(t("flash.saved"), "success")
        elif action == "fill":
            day = _day("first")
            days = {d for d in (f.get("day1", type=int), f.get("day2", type=int)) if d is not None and 0 <= d <= 6}
            if day is None or day < svc.today() or not days:
                flash(_say("اختاري تاريخ بداية من اليوم فصاعدًا، ويوم تغيير الموضوع.", "Choose a start date from today on, and the day the topic changes."), "error")
                return back
            n = svc.fill(day, min(max(f.get("weeks", type=int) or 4, 1), MAX_WEEKS), days)
            flash(_say(f"المواضيع التي أضيفت إلى الجدول: {n}.", f"Topics added to the schedule: {n}."), "success" if n else "info")
        elif action == "unslot":
            slot = db.get_or_404(TopicSlot, f.get("slot_id", type=int) or 0)
            db.session.delete(slot)
            flash(t("flash.deleted"), "info")
        elif action == "split":
            svc.save_split_default(f.get("size", type=int))
            flash(t("flash.saved"), "success")
        elif action == "topic":
            ar, en = (f.get("name_ar") or "").strip()[:120], (f.get("name_en") or "").strip()[:120]
            if not (ar or en):
                flash(_say("اكتبي اسم الموضوع.", "Write the topic's name."), "error")
                return back
            topic = QuestionTopic(name_ar=ar or en, name_en=en or ar)
            db.session.add(topic)
            db.session.commit()
            return redirect(url_for("admin.wheel_topic", topic_id=topic.id))
        else:
            abort(400)
        db.session.commit()
        return back
    topics = QuestionTopic.query.order_by(QuestionTopic.id).all()
    now, today = svc.current_slot(), svc.today()
    return render_template("admin/wheel.html", topics=topics, now=now, coming=svc.coming_slots(), today=today, ready=svc.ready,
                           next_day=today + timedelta(days=(6 - today.weekday()) % 7), levels=LEVELS, weeks=range(1, MAX_WEEKS + 1),
                           sizes=svc.SPLIT_SIZES, size=svc.split_default(), confirm=ConfirmForm())


@bp.route("/questions/<int:topic_id>", methods=["GET", "POST"])
@role_required(*STAFF)
def wheel_topic(topic_id):
    topic = db.get_or_404(QuestionTopic, topic_id)
    if request.method == "POST":
        _confirm()
        f, action = request.form, request.form.get("action")
        back = redirect(url_for("admin.wheel_topic", topic_id=topic.id))
        if action == "name":
            ar, en = (f.get("name_ar") or "").strip()[:120], (f.get("name_en") or "").strip()[:120]
            if not (ar or en):
                flash(_say("اكتبي اسم الموضوع.", "Write the topic's name."), "error")
                return back
            topic.name_ar, topic.name_en = ar or en, en or ar
        elif action == "delete_topic":
            if topic.slug or topic.slots:       # a ready topic would come back; a scheduled one is in use
                flash(_say("هذا الموضوع جاهز مع المنصة أو موجود في الجدول، فلا يمكن حذفه.",
                           "This topic came with the platform or is in the schedule, so it can't be deleted."), "error")
                return back
            db.session.delete(topic)
            db.session.commit()
            flash(t("flash.deleted"), "info")
            return redirect(url_for("admin.wheel"))
        elif action in ("save", "delete"):
            q = db.session.get(WheelQuestion, f.get("question_id", type=int) or 0) if f.get("question_id") else WheelQuestion(topic=topic)
            if q is None or q.topic_id not in (None, topic.id):
                abort(404)
            if action == "delete":
                if topic.slots and topic.count(q.level) <= 1:
                    flash(_say("هذا آخر سؤال في مستواه والموضوع مجدول. أضيفي بديلًا قبل حذفه.",
                               "This is the last question of its level and the topic is scheduled. Add another one first."), "error")
                    return back
                db.session.delete(q)
                flash(t("flash.deleted"), "info")
            else:
                en = (f.get("text_en") or "").strip()[:300]
                if not en or f.get("kind") not in KINDS or f.get("level") not in LEVELS:
                    db.session.rollback()
                    flash(_say("اكتبي السؤال بالإنجليزية واختاري نوعه ومستواه.", "Write the question in English, and choose its kind and level."), "error")
                    return back
                if q.id and topic.slots and q.level != f.get("level") and topic.count(q.level) <= 1:
                    flash(_say("هذا آخر سؤال في مستواه والموضوع مجدول. أضيفي بديلًا قبل تغيير مستواه.",
                               "This is the last question of its level and the topic is scheduled. Add another one first."), "error")
                    return back
                q.kind, q.level, q.text_en, q.text_ar = f.get("kind"), f.get("level"), en, (f.get("text_ar") or "").strip()[:300]
                db.session.add(q)
                flash(t("flash.saved"), "success")
        else:
            abort(400)
        db.session.commit()
        return back
    order = {k: i for i, k in enumerate(KINDS)}
    rows = {lv: sorted((q for q in topic.questions if q.level == lv), key=lambda q: (order.get(q.kind, 99), q.id)) for lv in LEVELS}
    return render_template("admin/wheel_topic.html", topic=topic, rows=rows, kinds=KINDS, levels=LEVELS, confirm=ConfirmForm())
