"""Linking a member's Telegram account to the reminder bot, and the bot's webhook."""
import hmac
import secrets

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import csrf, db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import MemberProfile
from . import bot, helper, team

bp = Blueprint("telegram", __name__)

REPLIES = {
    "linked": "✅ تم الربط! ستصلك هنا تذكيرات جلساتك في القلعة قبلها بيوم وبساعة وبنصف ساعة، "
              "ومهام كورسك اليومية أول ما تنزل، ورسائل متابعة لطيفة من فريق دورتك لو غبتي كم يوم 🤍\n"
              "عندك سؤال عن المنصة؟ اكتبيه هنا وتجاوبك دليلة.\n"
              "✅ Linked! You'll get reminders here 1 day, 1 hour and 30 minutes before your sessions, your daily course "
              "tasks when they open, and a friendly check-in from your course team if you're away for a few days. "
              "Questions about the platform? Write them here and Dalila answers.\n\n"
              "لإيقاف تذكيرات المهام فقط أرسلي /tasks_off، ولإيقاف كل التذكيرات /stop\n"
              "To stop task reminders only send /tasks_off, to stop everything /stop",
    "unknown": "أهلًا بكِ في بوت تذكيرات القلعة 🌸\nلربط حسابك افتحي المنصة ← قلعتي ← «تذكيرات تلغرام».\n\n"
               "Welcome to the Girls' Castle reminder bot. To link your account, open the platform → My Castle → "
               "“Telegram reminders”.",
    "stopped": "تم إيقاف التذكيرات وفك الربط. يمكنك الربط من جديد في أي وقت من المنصة.\n"
               "Reminders stopped and your account was unlinked.",
}


@bp.route("/my-castle/telegram/link")
@login_required
def link():
    if not bot.enabled():
        flash(t("tg.not_configured"), "info")
        return redirect(url_for("member.dashboard"))
    pr = current_user.profile
    if pr is None:
        abort(400)
    pr.telegram_link_token = secrets.token_urlsafe(18)[:24]
    db.session.commit()
    return redirect(f"https://t.me/{current_app.config['TELEGRAM_BOT_USERNAME']}?start={pr.telegram_link_token}")


@bp.route("/my-castle/telegram/settings", methods=["POST"])
@login_required
def settings():
    if not ConfirmForm().validate_on_submit():
        abort(400)
    pr = current_user.profile
    action = request.form.get("action")
    if action == "unlink":
        pr.telegram_chat_id = None
        pr.telegram_link_token = None
    elif action == "toggle":
        pr.telegram_reminders = not pr.telegram_reminders
    elif action == "tasks_toggle":
        pr.task_reminders = not pr.task_reminders
    elif action == "streak_toggle":
        pr.streak_reminders = not pr.streak_reminders
    elif action == "email_toggle":
        pr.email_reminders = not pr.email_reminders
    else:
        abort(400)
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(request.form.get("next") if (request.form.get("next") or "").startswith("/") else url_for("member.dashboard"))


@bp.route("/telegram/webhook", methods=["POST"])
@csrf.exempt
@limiter.limit("120 per minute")
def webhook():
    if not bot.enabled():
        abort(404)
    got = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(got, bot.webhook_secret()):
        abort(403)
    update = request.get_json(silent=True) or {}
    if update.get("callback_query"):
        _button(update["callback_query"])
        return jsonify(ok=True)
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    text = (msg.get("text") or "").strip()
    if chat.get("type") in ("group", "supergroup"):
        team.remember_group(chat)   # lets staff pick the team group in Admin -> Team group
        return jsonify(ok=True)
    if chat.get("type") != "private" or not text:
        return jsonify(ok=True)
    chat_id = str(chat.get("id"))
    if text.startswith("/start"):
        token = text.split(maxsplit=1)[1].strip() if " " in text else ""
        pr = MemberProfile.query.filter_by(telegram_link_token=token).first() if token else None
        if pr:
            # one Telegram account belongs to one member
            MemberProfile.query.filter(MemberProfile.telegram_chat_id == chat_id, MemberProfile.id != pr.id) \
                .update({"telegram_chat_id": None})
            pr.telegram_chat_id, pr.telegram_link_token, pr.telegram_reminders = chat_id, None, True
            db.session.commit()
            bot.send(chat_id, REPLIES["linked"])
        else:
            bot.send(chat_id, REPLIES["unknown"])
    elif text.startswith("/stop"):
        MemberProfile.query.filter_by(telegram_chat_id=chat_id).update({"telegram_chat_id": None})
        db.session.commit()
        bot.send(chat_id, REPLIES["stopped"])
    elif text in ("/tasks_off", "/tasks_on") and (
            pr := MemberProfile.query.filter_by(telegram_chat_id=chat_id).first()):
        from .task_nudges import set_wanted
        bot.send(chat_id, set_wanted(pr, text == "/tasks_on"))
    elif text in ("/streak_off", "/streak_on") and (
            pr := MemberProfile.query.filter_by(telegram_chat_id=chat_id).first()):
        from .streak_nudges import set_wanted as streak_wanted
        bot.send(chat_id, streak_wanted(pr, text == "/streak_on"))
    else:
        pr = MemberProfile.query.filter_by(telegram_chat_id=chat_id).first()
        if pr:   # a linked member writing back (often answering an absence message): pass it to the course team
            from ..contact import trainer_contact_url
            from ..i18n import translate
            from ..leads import NEXT_COURSE, ask_next_course
            from .level_plan import reply as level_reply
            if len(text) < 80 and (NEXT_COURSE.search(text) or "next course" in text.lower()):
                from .absence import lang_of
                from .signup_nudges import TEXT
                ask_next_course(pr.user)
                lang = lang_of(pr.user)
                teacher = pr.program_interest.contact_link() if pr.program_interest else trainer_contact_url()
                bot.send(chat_id, TEXT[lang]["asked"], button=(translate("teacher.button", lang), teacher) if teacher else None)
            elif said := level_reply(pr, text):       # her level, or what she wants English for
                bot.send(chat_id, said)
            elif helper.asks(pr, text):               # a question about the platform: Dalila answers
                helper.reply(pr, text, msg.get("message_id"))
            else:
                from .absence import note_reply
                bot.send(chat_id, note_reply(pr, text))
        else:
            bot.send(chat_id, REPLIES["unknown"])
    return jsonify(ok=True)


def _button(query):
    """A member pressed a button under a bot message: the help offer (app/telegram/task_nudges.py), or what she wants
    English for (app/telegram/level_plan.py), her answer to an invitation (app/telegram/event_invites.py), or "send my question to the team" (helper.py)."""
    chat = (query.get("message") or {}).get("chat") or {}
    data = query.get("data") or ""
    bot.answered(query.get("id"))
    if chat.get("type") != "private" or not data.startswith(("help:", "goal:", "evi:", "sup:")):
        return
    pr = MemberProfile.query.filter_by(telegram_chat_id=str(chat.get("id"))).first()
    if pr is None:
        bot.send(str(chat.get("id")), REPLIES["unknown"])
        return
    if data == "sup:team":      # «send it to the team» under Dalila's answer: the question is the message she answered
        asked = ((query.get("message") or {}).get("reply_to_message") or {}).get("text")
        if asked:
            helper.pass_on(pr, asked)
        return
    if data.startswith("evi:"):
        from .event_invites import answer as invite_answer
        bot.send(pr.telegram_chat_id, invite_answer(pr, data.removeprefix("evi:")))
        return
    if data.startswith("goal:"):
        from .level_plan import answer
        said = answer(pr, data.removeprefix("goal:"))
        if said:
            bot.send(pr.telegram_chat_id, said)
        return
    from .task_nudges import answer_help
    bot.send(pr.telegram_chat_id, answer_help(pr, data.removeprefix("help:")))


@bp.route("/reminders/email/stop/<token>", methods=["GET", "POST"])
@limiter.limit("30 per hour")
def email_stop(token):
    """The stop link at the bottom of every absence email: works without signing in. GET only shows the page
    (mail scanners open links), the button POSTs."""
    from .absence import user_from_token
    user = user_from_token(token)
    if user is None or user.profile is None:
        abort(404)
    done = False
    if request.method == "POST":
        if not ConfirmForm().validate_on_submit():
            abort(400)
        user.profile.email_reminders = request.form.get("action") == "resume"
        db.session.commit()
        done = True
    return render_template("telegram/email_stop.html", user=user, token=token, done=done,
                           on=user.profile.email_reminders)
