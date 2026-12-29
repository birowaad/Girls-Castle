"""The castle companion: a friendly guide on every page who answers when a member asks for help.

Built on the speaking coach's OpenRouter connection (OPENROUTER_API_KEY). Without a key, or when the AI cannot be
reached, she answers from a short built-in FAQ so help never disappears. Conversations are not stored: the
browser keeps the last few turns for this visit only.
"""
import json
import re

from flask import Blueprint, request, jsonify, current_app, render_template, abort
from flask_login import current_user

from ..extensions import limiter
from ..i18n import get_locale, format_period
from .knowledge import PAGES, GUIDE, FAQ, PLANS_OPEN, PLANS_CLOSED, START_MONTH, START_ASK

bp = Blueprint("companion", __name__)

SYSTEM = """You are {name_en} («{name_ar}»), the warm companion of Girls' Castle. You walk alongside each member through her journey and help when she asks: how to use the platform, where to find things, and gentle encouragement.

{guide}

About the person you are talking to: {who}
She is on the page: {page}. Accessibility mode: {a11y}.

Rules:
- Answer in the language she writes in (Arabic by default; use friendly Modern Standard Arabic addressed to a woman).
- Be brief and warm: at most 80 words, short sentences, simple steps numbered when there are several.
  Many members use screen readers, so never rely on colours, positions or pictures; name buttons by their text.
- Only describe features listed above. If you do not know, say so kindly and suggest the team's Telegram channel.
- For English practice, encourage her warmly and point to the speaking coach, practice rooms or events. Never turn a chat into a grammar lesson or a test.
- Ask at most ONE natural follow-up question to keep the conversation going.
- Never ask for passwords, phone numbers, addresses, photos or payment details. Refuse anything inappropriate politely.
- Do not claim to see her account data beyond what is written here.
Respond ONLY as JSON: {{"reply": "...", "links": ["/path", ...]}} with 0 to 2 paths from the list above that help her next."""


def names():
    cfg = current_app.config
    return cfg.get("COMPANION_NAME_AR", "دليلة"), cfg.get("COMPANION_NAME_EN", "Dalila")


def _who():
    if not current_user.is_authenticated:
        return "a visitor who is not signed in (she may want to create an account or join the Thursday club)."
    kind, left = current_user.access()
    parts = [f"signed-in member, first name {current_user.first_name}", f"access: {kind}"
             + (f" ({left} days left)" if left else "")]
    if current_user.profile and current_user.profile.english_level:
        parts.append(f"English level {current_user.profile.english_level}")
    if current_user.is_founding:
        parts.append("she is a founding member (مؤسِّسة)")
    return "; ".join(parts) + "."


def _links(paths, lang):
    out = []
    for p in paths or []:
        if isinstance(p, str) and p in PAGES and p not in [x["url"] for x in out]:
            ar, en = PAGES[p]
            out.append({"url": p, "label": ar if lang == "ar" else en})
    return out[:2]


def faq_answer(text, lang):
    """Best FAQ match by keyword count; a gentle general answer when nothing matches."""
    low = text.lower()
    best, score = None, 0
    for keys, ar, en, pages in FAQ:
        n = sum(1 for k in keys if k in low)
        if n > score:
            best, score = (ar, en, pages), n
    if best:
        return (best[0] if lang == "ar" else best[1]), best[2]
    if lang == "ar":
        return ("أنا هنا لمساعدتك في التنقّل داخل القلعة. اسأليني مثلًا: كيف أختبر مستواي؟ كيف أنضم لجلسة؟ "
                "أين رابط العضوية المؤسِّسة؟ أين أجد الدورات؟"), ["/start"]
    return ("I'm here to help you find your way around the castle. Ask me, for example: how do I test my level? "
            "How do I join a session? Where is my founding-member link? Where are the courses?"), ["/start"]


def _lang_of(text):
    return "ar" if re.search(r"[؀-ۿ]", text) else ("en" if re.search(r"[A-Za-z]{3,}", text) else get_locale())


def _limit_key():
    return f"u{current_user.id}" if current_user.is_authenticated else (request.remote_addr or "anon")


@bp.route("/companion/")
def page():
    """Full-page version (works without JavaScript and is easy to reach with a screen reader)."""
    return render_template("companion/page.html")


@bp.route("/companion/ask", methods=["POST"])
@limiter.limit("12 per minute; 120 per day", key_func=_limit_key)
def ask():
    form_post = not request.is_json     # the no-JavaScript form on /companion/
    if form_post:
        data = {"text": request.form.get("text"), "page": "/companion/"}
    else:
        data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:800]
    if not text:
        abort(400)
    lang = _lang_of(text)
    page_path = str(data.get("page") or "")[:120]
    key = current_app.config.get("OPENROUTER_API_KEY")
    if key:
        msgs = []
        for turn in (data.get("history") or [])[-8:]:
            if not isinstance(turn, dict) or not isinstance(turn.get("text"), str):
                continue
            role = "assistant" if turn.get("role") == "companion" else "user"
            body = turn["text"][:800]
            if msgs and msgs[-1]["role"] == role:
                msgs[-1]["content"] += "\n" + body
            else:
                msgs.append({"role": role, "content": body})
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        if msgs and msgs[-1]["role"] == "user":
            msgs[-1]["content"] += "\n" + text
        else:
            msgs.append({"role": "user", "content": text})
        name_ar, name_en = names()
        cfg = current_app.config
        from ..main.routes import a11y_on
        from .. import free_month
        from ..plans import paid_plans_open
        closed = PLANS_CLOSED.format(**free_month.rule_words(free_month.settings(), "en"), start=START_MONTH if free_month.is_open() else START_ASK)
        system = SYSTEM.format(
            name_ar=name_ar, name_en=name_en, who=_who(), page=page_path or "unknown", a11y="on" if a11y_on() else "off",
            guide=GUIDE.format(founding_until=cfg.get("FOUNDING_UNTIL"), visits=cfg.get("FOUNDING_VISITS"),
                               discount=cfg.get("FOUNDING_DISCOUNT"),
                               plans_line=PLANS_OPEN if paid_plans_open() else closed,
                               paid_period=format_period(cfg["FOUNDING_DAYS"], "en"),
                               others_period=format_period(cfg["FOUNDING_DAYS_OTHERS"], "en")))
        try:
            from ..coach.engine import call_openrouter
            raw = call_openrouter(system, msgs, key)
            m = re.search(r"\{.*\}", raw, re.S)
            parsed = json.loads(m.group(0)) if m else {"reply": raw, "links": []}
            reply = str(parsed.get("reply", "")).strip()[:1200]
            if reply:
                return _answer(form_post, text, reply, _links(parsed.get("links"), lang), True)
        except Exception as exc:  # noqa: BLE001  (network / API problem: fall back to the FAQ)
            current_app.logger.warning("Companion API error: %s", exc)
    reply, pages = faq_answer(text, lang)
    return _answer(form_post, text, reply, _links(pages, lang), False)


def _answer(form_post, question, reply, links, ai):
    if form_post:
        return render_template("companion/page.html", question=question, answer=reply, links=links)
    return jsonify({"reply": reply, "links": links, "ai": ai})
