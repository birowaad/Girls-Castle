"""Speaking coach: AI replies through the Anthropic API when a key is set, otherwise a built-in practice mode."""
import json
import random
import re
import time
import urllib.error
import urllib.request
from datetime import date

from flask import current_app

BANK = [
    ("Describe your morning routine.", "صفي روتينك الصباحي.",
     ["What is the first thing you do?", "How long does it take you to get ready?", "What would your perfect morning look like?"]),
    ("Talk about a woman who inspires you.", "تحدّثي عن امرأة تلهمك.",
     ["How do you know her?", "What did she teach you?", "How are you similar to her?"]),
    ("Describe your favourite place in your city.", "صفي مكانك المفضّل في مدينتك.",
     ["Why do you like it?", "Who do you go there with?", "What can you see and hear there?"]),
    ("Tell me about a skill you want to learn.", "حدّثيني عن مهارة تريدين تعلّمها.",
     ["Why is it important to you?", "How will you start?", "What might be difficult?"]),
    ("What do you do to relax after a busy day?", "ماذا تفعلين لتسترخي بعد يوم مزدحم؟",
     ["Is it different at the weekend?", "What helps you sleep well?", "What would you recommend to a friend?"]),
    ("Describe a meal that reminds you of home.", "صفي طبقًا يذكّرك ببيتك.",
     ["Who usually cooks it?", "When do you eat it?", "Can you explain how to make it?"]),
    ("Talk about a challenge you overcame.", "تحدّثي عن تحدٍّ تغلّبتِ عليه.",
     ["What was the hardest part?", "Who helped you?", "What did you learn?"]),
]
LINKERS = {"because", "however", "although", "so", "but", "then", "first", "after", "also", "when", "while", "finally"}


def bank_for(day):
    return BANK[day.toordinal() % len(BANK)]


IDLE_CAP = 120         # a pause longer than this (she left the page) does not count as conversation time
HISTORY_TURNS = 40     # messages the AI sees: enough to remember a whole 10-15 minute conversation


def talk_seconds(messages, now=None):
    """Conversation time: the time between her answers (thinking, speaking, reading), long pauses cut to IDLE_CAP."""
    times = [m.created_at for m in messages if m.role == "member"]
    if now and times:
        times.append(now)
    return int(sum(min(max((b - a).total_seconds(), 0), IDLE_CAP) for a, b in zip(times, times[1:])))


def completion(messages):
    """Today's practice is done after COACH_GOAL_MINUTES of conversation. The number of answers never matters."""
    mine = [m for m in messages if m.role == "member"]
    words = sum(len(re.findall(r"[A-Za-z']+", m.body)) for m in mine)
    seconds = talk_seconds(messages)
    return {"turns": len(mine), "words": words, "seconds": seconds,
            "done": seconds >= current_app.config["COACH_GOAL_MINUTES"] * 60}


def resent_reply(history, text, now):
    """The coach's stored reply when this is the same answer sent again (double tap, retry on a weak network), else
    None. A short answer such as "yes" is a normal reply to two questions in a row, so only an instant repeat counts."""
    mine = [m for m in history if m.role == "member"]
    if not mine or mine[-1].body != text:
        return None
    window = 3 if len(text.split()) < 4 else 120
    if (now - mine[-1].created_at).total_seconds() > window:
        return None
    return history[-1].body if history[-1].role == "coach" else ""


SYSTEM = """You are "Coach Castle", a warm, patient English conversation partner inside Girls' Castle, a women-only English learning community.
The learner's level is {level}. Today's topic: "{challenge}".
You have been talking for about {minutes} minutes. A session usually lasts 10 to 15 minutes.

How every turn works:
1. Listen first. React in a few words to what she ACTUALLY said, using a detail from her answer. If she asked you something, answer it briefly.
2. Then do ONE thing: ask one question that follows naturally from her answer, OR, if she is stuck, offer one small idea or sentence starter she can use, OR invite her to go on.
3. Stop and wait for her. She should talk more than you.

Rules:
- 1 to 3 short sentences. Never more than one question. End your reply at the question.
- Never answer your own question, never write her lines, never guess what she will say, never list several questions or options.
- Move step by step: greeting and small talk first, then lead gently into the topic, then go deeper (details, reasons, feelings, examples, comparisons). Do not jump to an unrelated subject, and do not ask something she has already answered.
- If her answer is very short, encourage her with an easier or more specific question. If she says she does not know, suggest a sentence starter such as "You could start with: I usually ...".
- Her words often come from speech recognition. Ignore punctuation, capital letters and stray words. If you truly cannot understand her, say so kindly and ask her to say it again; do not guess.
- Use simple, natural English for her level (A1-A2: very short sentences; B1-B2: everyday English; B2-C1: richer language).
- Do not correct every error and never mock one. For an important or repeated mistake, put ONE brief, gentle correction in "tip". Most turns need no tip.
- No generic praise such as "Great answer" on every turn. Never ask her to summarise.
- Do not end the conversation yourself before 10 minutes. After about 15 minutes you may ask, once, if she would like to continue or finish. If she wants to stop, say a short warm goodbye with no question.
- If she writes in Arabic, answer in English and add a very short Arabic hint in brackets.
- Do not ask for personal details such as phone numbers, addresses or photos. Politely steer inappropriate requests back to practice.
Respond ONLY as JSON: {{"reply": "...", "tip": "..."}}  (tip may be an empty string)."""

TROUBLE = "I'm having trouble connecting to the AI right now. Please try again in a moment, or keep typing your answers."


def tidy(text):
    """Keep the coach to her turn, also when a weaker model ignores the rules: no lines written for the learner,
    at most three sentences before the question, and nothing after the first question (she answers next)."""
    text = re.split(r"\n\s*\**(?:You|Learner|Student|Member|User|Her)\**\s*:", text.strip())[0]
    text = re.sub(r"^\**(?:Coach Castle|Coach)\**\s*:\**\s*", "", text)
    parts = re.split(r"(?<=[.!?؟])\s+", text.strip())
    asked = next((i for i, x in enumerate(parts) if x.endswith(("?", "؟"))), None)
    if asked is None:
        return " ".join(parts[:4])
    hint = [x for x in parts[asked + 1:asked + 2] if re.match(r"^[(\[][^A-Za-z]*[)\]][.!?؟]?$", x)]   # (Arabic hint)
    return " ".join(parts[:asked][:3] + [parts[asked]] + hint)


def parse_reply(raw):
    """(reply, tip) from the model's answer; copes with broken JSON and plain text."""
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        d = json.loads(m.group(0), strict=False) if m else None
    except ValueError:
        d = None
    if isinstance(d, dict):
        return tidy(str(d.get("reply") or "")), str(d.get("tip") or "").strip()
    m = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)', raw, re.S)      # cut off or badly quoted JSON
    if m:
        return tidy(m.group(1).replace('\\"', '"').replace("\\n", " ")), ""
    return ("" if raw.lstrip().startswith("{") else tidy(raw)), ""


def _fallback(challenge_en, challenge_q, history, text):
    """Basic practice mode (no AI key): first her greeting, then the topic, then the topic's own follow-up questions
    in order, then open questions so the conversation never stops."""
    coach = [m.body for m in history if m.role == "coach"]
    if not coach and challenge_q:
        hello = "I'm doing well, thank you!" if re.search(r"how are you|and you", text, re.I) else "Thank you for telling me."
        return f"{hello} Let's start with today's topic: {challenge_en}", ""
    nxt = next((q for q in challenge_q if not any(q in a for a in coach)), None)
    if not nxt:
        last = coach[-1] if coach else ""
        nxt = random.choice([q for q in ("Can you tell me more about that?", "Why is that important to you?",
                                         "How did that make you feel?", "What happened next?",
                                         "Can you give me an example?") if q not in last])
    return f"{random.choice(['I see.', 'Thank you for sharing that.', 'Interesting!'])} {nxt}", ""


# ---------------------------------------------------------------- which AI model answers
# Recommended: Claude Haiku 5.5 (fast, follows the coach rules and the JSON format reliably, about $0.10 / $0.50 per
# million tokens: roughly 4,000 coach replies for $1). Through OpenRouter its name is "anthropic/claude-haiku-5.5";
# with a direct Anthropic key it is "claude-haiku-5-5". "openrouter/free" picks a random free model: it costs nothing
# but answers less reliably and OpenRouter allows only 50 free requests a day (1,000 after a one-time $10 top-up).
FREE_MODEL = "openrouter/free"


def openrouter_model(name):
    """The OpenRouter name of a model, also when the setting holds the Anthropic spelling (claude-haiku-5-5)."""
    name = (name or FREE_MODEL).strip()
    if "/" not in name and name.startswith("claude-"):
        parts = name.split("-")
        # claude-haiku-5-5 -> anthropic/claude-haiku-5.5 ; claude-opus-4-8 -> anthropic/claude-opus-4.8
        if len(parts) >= 4 and parts[-1].isdigit() and parts[-2].isdigit():
            name = "-".join(parts[:-2]) + f"-{parts[-2]}.{parts[-1]}"
        name = "anthropic/" + name
    return name


def anthropic_model(name):
    """The Anthropic API name of a model (anthropic/claude-haiku-5.5 -> claude-haiku-5-5)."""
    name = (name or "").strip()
    if name.startswith("anthropic/"):
        name = name.split("/", 1)[1].replace(".", "-")
    return name if name.startswith("claude-") else "claude-haiku-5-5"


def call_claude(system, messages, key, max_tokens=1024, model=None):
    """One Messages API call; returns the reply text. Used when ANTHROPIC_API_KEY is set and OpenRouter is not.
    Haiku 5.5 thinks before answering and that thinking counts towards max_tokens, so leave room for it;
    effort "low" keeps these short chat replies quick and cheap."""
    body = json.dumps({"model": model or anthropic_model(current_app.config["COACH_MODEL"]), "max_tokens": max_tokens,
                       "output_config": {"effort": "low"}, "system": system, "messages": messages}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, method="POST", headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode())
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()


def call_openrouter(system, messages, key, max_tokens=1024):
    """One OpenRouter (OpenAI-compatible) chat call; returns the reply text.
    When the chosen model is a paid one, OpenRouter falls back to the free models by itself if that model is down
    or the credit has run out, so the coach keeps answering."""
    model = openrouter_model(current_app.config["COACH_MODEL"])
    payload = {"model": model, "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}] + messages}
    fallback = openrouter_model(current_app.config.get("COACH_FALLBACK_MODEL") or FREE_MODEL)
    if fallback != model:
        payload["models"] = [model, fallback]
    if model.startswith("anthropic/"):
        payload["reasoning"] = {"effort": "low"}     # short chat replies: think briefly, answer fast
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(payload).encode(),
                                 method="POST", headers={"Authorization": f"Bearer {key}",
                                                         "Content-Type": "application/json",
                                                         "X-Title": "Girls' Castle speaking coach"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        error_body = e.read().decode()[:200]
        raise RuntimeError(f"OpenRouter API error (HTTP {e.code}): {error_body}")
    return (data["choices"][0]["message"].get("content") or "").strip()


def ai_enabled():
    c = current_app.config
    return bool(c.get("OPENROUTER_API_KEY") or c.get("ANTHROPIC_API_KEY"))


def reply(level, challenge_en, challenge_q, history, text, opening="", minutes=0):
    """Return (reply, tip, used_ai). `opening` is the greeting shown at the top of the chat (it asks the first
    question, so the AI must know it); `minutes` is how long they have been talking."""
    cfg = current_app.config
    or_key, an_key = cfg.get("OPENROUTER_API_KEY"), cfg.get("ANTHROPIC_API_KEY")
    if not (or_key or an_key):
        answer, tip = _fallback(challenge_en, challenge_q, history, text)
        return answer, tip, False
    turns = [("user" if m.role == "member" else "assistant", m.body) for m in history if m.body != TROUBLE]
    if opening:
        turns.insert(0, ("assistant", opening))
    msgs = []
    for role, body in turns[-HISTORY_TURNS:] + [("user", text)]:
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n" + body
        else:
            msgs.append({"role": role, "content": body})
    if msgs[0]["role"] != "user":
        msgs.insert(0, {"role": "user", "content": "(The learner has joined the chat.)"})
    system = SYSTEM.format(level=level, challenge=challenge_en, minutes=int(minutes))
    started = time.monotonic()
    for attempt in (1, 2):      # free models sometimes fail or answer with nothing: try once more, if there is time
        try:
            raw = call_openrouter(system, msgs, or_key) if or_key else call_claude(system, msgs, an_key)
            answer, tip = parse_reply(raw)
            if answer:
                return answer[:800], tip[:300], True
            current_app.logger.warning("Coach: empty AI reply (attempt %s)", attempt)
        except Exception as exc:
            current_app.logger.warning("Coach API error (attempt %s): %s", attempt, exc)
        if time.monotonic() - started > 12:
            break
    return TROUBLE, "", False
