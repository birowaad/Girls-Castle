"""Speaking coach: AI replies through the Anthropic API when a key is set, otherwise a built-in practice mode."""
import json
import random
import re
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


def completion(messages):
    """Daily challenge done after 3 member turns."""
    mine = [m for m in messages if m.role == "member"]
    words = sum(len(re.findall(r"[A-Za-z']+", m.body)) for m in mine)
    return {"turns": len(mine), "words": words, "done": len(mine) >= 3}


SYSTEM = """You are "Coach Castle", a warm, encouraging English speaking companion inside Girls' Castle, a women-only English learning community.
The learner's level is {level}. Today's speaking challenge: "{challenge}".
Rules:
- Reply directly to what the learner actually said. Reference specific details from her answer.
- Use simple, natural English suited to the learner's level (A1-A2: very short sentences; B1-B2: everyday English; B2-C1: richer language).
- Keep the conversation on today's challenge. Ask at most ONE relevant follow-up question that builds on what she said.
- Keep replies under 60 words. Be kind; never mock mistakes.
- Do not use generic praise like "Great answer" or "Thank you for sharing" on every turn.
- Never ask the learner to summarise her answer in two sentences.
- Do not correct every error. If an important or repeated mistake needs attention, give ONE brief, gentle correction at most. Otherwise give one short tip to sound more natural, or none.
- If she writes in Arabic, answer in English and add a very short Arabic hint in brackets.
- Do not ask for personal details such as phone numbers, addresses or photos. Politely steer off-topic or inappropriate requests back to practice.
- Make her feel confident and encouraged, not examined.
Respond ONLY as JSON: {{"reply": "...", "tip": "..."}}  (tip may be an empty string)."""


def _fallback(challenge_q, history, text):
    """Basic practice mode (no AI key, or the AI is unreachable): the challenge's own follow-up questions in order,
    then open questions so the conversation never stops."""
    asked = {m.body for m in history if m.role == "coach"}
    nxt = next((q for q in challenge_q if not any(q in a for a in asked)), None)
    praise = random.choice(["Lovely to hear that.", "I like hearing about that.", "That's nice to hear.", "Interesting!"])
    if not nxt:
        nxt = random.choice(["Can you tell me more about that?", "Why is that important to you?",
                             "How did that make you feel?", "What happened next?", "Can you give me an example?"])
    return f"{praise} {nxt}", ""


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


def reply(level, challenge_en, challenge_q, history, text):
    """Return (reply, tip, used_ai)."""
    cfg = current_app.config
    or_key, an_key = cfg.get("OPENROUTER_API_KEY"), cfg.get("ANTHROPIC_API_KEY")
    if not (or_key or an_key):
        answer, tip = _fallback(challenge_q, history, text)
        return answer, tip, False
    msgs = []
    for m in history[-12:]:
        role = "user" if m.role == "member" else "assistant"
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n" + m.body
        else:
            msgs.append({"role": role, "content": m.body})
    if msgs and msgs[-1]["role"] == "user":
        msgs[-1]["content"] += "\n" + text
    else:
        msgs.append({"role": "user", "content": text})
    if msgs[0]["role"] != "user":
        msgs.insert(0, {"role": "user", "content": "(starting the challenge)"})
    system = SYSTEM.format(level=level, challenge=challenge_en)
    try:
        raw = call_openrouter(system, msgs, or_key) if or_key else call_claude(system, msgs, an_key)
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            parsed = json.loads(m.group(0)) if m else {"reply": raw, "tip": ""}
        except ValueError:
            parsed = {"reply": raw, "tip": ""}
        return str(parsed.get("reply", ""))[:800] or "Could you tell me more?", str(parsed.get("tip", ""))[:300], True
    except Exception as exc:
        current_app.logger.warning("Coach API error: %s", exc)
        return ("I'm having trouble connecting to the AI right now. Please try again in a moment, or keep typing your answers.", "", False)
