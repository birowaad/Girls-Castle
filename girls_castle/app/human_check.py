"""'I'm not a robot' check for the sign-up form.

Two modes, chosen automatically:
- Cloudflare Turnstile, when TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY are set (free; usually just a tick, often
  nothing at all to do).
- Otherwise a built-in short code: four digits drawn as a picture. For members who cannot see the picture, the same
  box also accepts the answer to a short written sum, so screen readers work too.
A hidden "website" box (empty for people, filled by many bots) is checked in both modes.
"""
import json
import random
import secrets
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app, session

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
SESSION_KEY = "human_check"
DIGITS = "23456789"  # no 0/1, they look like O/l
NUM_AR = ["صفر", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة"]
NUM_EN = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]


def enabled():
    return bool(current_app.config.get("HUMAN_CHECK", True))


def turnstile_site_key():
    cfg = current_app.config
    if cfg.get("TURNSTILE_SITE_KEY") and cfg.get("TURNSTILE_SECRET_KEY"):
        return cfg["TURNSTILE_SITE_KEY"]
    return None


def new_challenge():
    """Make a fresh code and sum for this visitor and keep the answers in her (signed) session."""
    rnd = secrets.SystemRandom()
    a, b = rnd.randint(1, 9), rnd.randint(1, 9)
    session[SESSION_KEY] = {"code": "".join(rnd.choice(DIGITS) for _ in range(4)), "a": a, "b": b}
    return session[SESSION_KEY]


def new_code():
    """A different picture code, keeping the written question (it is already on the page)."""
    ch = dict(current_challenge())
    ch["code"] = "".join(secrets.SystemRandom().choice(DIGITS) for _ in range(4))
    session[SESSION_KEY] = ch


def current_challenge():
    return session.get(SESSION_KEY) or new_challenge()


def question(lang):
    ch = current_challenge()
    if lang == "ar":
        return f"كم يساوي {NUM_AR[ch['a']]} زائد {NUM_AR[ch['b']]}؟"
    return f"What is {NUM_EN[ch['a']]} plus {NUM_EN[ch['b']]}?"


def code_svg():
    """The current code as a slightly wavy picture (text in an SVG; enough to stop simple form-filling bots)."""
    code = current_challenge()["code"]
    rnd = random.Random()
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="160" height="56" viewBox="0 0 160 56">',
             '<rect width="160" height="56" rx="10" fill="#fbf3ef"/>']
    for _ in range(5):
        parts.append(f'<path d="M{rnd.randint(0, 30)} {rnd.randint(8, 48)} Q{rnd.randint(50, 110)} {rnd.randint(0, 56)} '
                     f'{rnd.randint(130, 160)} {rnd.randint(8, 48)}" stroke="#d9b8ad" stroke-width="1.6" fill="none"/>')
    for i, ch in enumerate(code):
        x, y, rot = 22 + i * 36, rnd.randint(36, 44), rnd.randint(-18, 18)
        parts.append(f'<text x="{x}" y="{y}" transform="rotate({rot} {x} {y})" font-family="Georgia,serif" '
                     f'font-size="{rnd.randint(28, 34)}" font-weight="700" fill="#7a1f3d">{ch}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _verify_turnstile(token, remote_ip):
    if not token:
        return False
    data = {"secret": current_app.config["TURNSTILE_SECRET_KEY"], "response": token}
    if remote_ip:
        data["remoteip"] = remote_ip
    req = urllib.request.Request(VERIFY_URL, data=urllib.parse.urlencode(data).encode())
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return bool(json.loads(r.read().decode()).get("success"))
    except (urllib.error.URLError, ValueError, TimeoutError):
        # Cloudflare unreachable: don't lock real women out of signing up; the rate limit still applies.
        current_app.logger.warning("Turnstile verify unreachable; allowing sign-up")
        return True


def verify(form_data, remote_ip=None):
    """True when the submitted form passes the check. A used built-in code is replaced so it can't be reused."""
    if not enabled():
        return True
    if (form_data.get("website") or "").strip():
        return False
    if turnstile_site_key():
        return _verify_turnstile(form_data.get("cf-turnstile-response"), remote_ip)
    ch = session.get(SESSION_KEY)
    answer = "".join((form_data.get("human_code") or "").split())
    answer = answer.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    ok = bool(ch and answer and (answer == ch["code"] or answer == str(ch["a"] + ch["b"])))
    new_challenge()
    return ok
