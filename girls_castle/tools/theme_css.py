"""Make the style sheets ready for night mode.

How night mode works: every colour that must change at night is written as `var(--d-NAME, DAY COLOUR)`.
By day no --d-* variable exists, so the browser uses the day colour exactly as written. At night
css/theme.css defines the --d-* palette (and the shared names --ink, --card, --line ...) in one place.
To keep one box in its day colours at night, give it the class `keep-day`.

A colour that must be the same day and night: `var(--d-keep, COLOUR)` (--d-keep is never defined).

You can write those tokens by hand, or write plain colours and let this script add them:

    python tools/theme_css.py            # rewrites css/*.css and the <style>/style="" colours in templates
    python tools/theme_css.py --check    # only lists the colours that still need a token (exit code 1)

It is safe to run again and again: colours that already have a token are left alone.
"""
import colorsys
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent / "app"
CSS = [p for p in sorted((ROOT / "static/css").glob("*.css")) if p.name not in ("fonts.css", "theme.css")]
HTML = [p for p in sorted((ROOT / "templates").rglob("*.html")) if p.name != "certificate.html"]  # printed: stays a day page

VARS = {"burgundy": "#651522", "burgundy-dark": "#4a101a", "ruby": "#a51f32", "gold": "#c69a52", "gold-text": "#8a5a1e",
        "peach": "#f8e4dc", "coral": "#d98d82", "ivory": "#fff9f3", "ink": "#5a141e", "muted": "#8a6a6f",
        "line": "#e8d4ca", "card": "#ffffff"}
SELF_THEMED = {"gold-text", "peach", "coral", "ivory", "ink", "muted", "line", "card"}   # theme.css redefines these names

WRAPPED = re.compile(r"var\(--d-[\w-]+,\s*((?:[^()]|\((?:[^()]|\([^()]*\))*\))*)\)")
VEILED = re.compile(r"rgba\(var\(--d-veil,\s*([\d, ]+)\),")
COLOUR = re.compile(r"url\([^)]*\)|var\(--[\w-]+(?:,[^()]*(?:\([^()]*\))?[^()]*)?\)|#[0-9a-fA-F]{3,8}\b|rgba?\([^()]*\)|\bwhite\b|\bblack\b")
DECL = re.compile(r"(?P<head>(?:^|(?<=[;{\s]))(?P<prop>background(?:-color|-image)?|color|fill|stroke|outline(?:-color)?|box-shadow|"
                  r"text-decoration(?:-color)?|border(?:-(?:top|bottom|left|right|block|inline)(?:-(?:start|end))?)?(?:-color)?)\s*:\s*)"
                  r"(?P<val>(?:url\([^)]*\)|[^;{}])+)")


def rgb(token):
    """(r, g, b, alpha) of a colour token, or None."""
    m = re.match(r"var\(--([\w-]+)", token)
    if m:
        token = VARS.get(m[1], "")
    token = {"white": "#fff", "black": "#000"}.get(token, token)
    if token.startswith("#"):
        h = token[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (int(h[6:8], 16) / 255 if len(h) == 8 else 1.0,)
    m = re.match(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,/\s]+([\d.]+))?", token)
    return (int(m[1]), int(m[2]), int(m[3]), float(m[4] or 1)) if m else None


def family(c):
    """light / gold (stays, dark text on it) / dark, plus the hue group of a colour."""
    r, g, b = (x / 255 for x in c[:3])
    h, lum, _ = colorsys.rgb_to_hls(r, g, b)
    h, chroma = h * 360, (max(c[:3]) - min(c[:3]))
    tone = "light" if lum > .84 else "mid" if lum > .42 else "dark"
    hue = "grey" if chroma < 12 else "green" if 75 <= h < 170 else "blue" if 170 <= h < 290 else "gold" if 24 <= h < 75 else "red"
    if hue == "gold" and chroma > 62 and lum > .42 and not (lum > .88 and chroma < 80):
        tone = "gold"
    return tone, hue, chroma, lum


def surface(c):
    tone, hue, chroma, _ = family(c)
    if hue == "green":
        return "ok"
    if hue == "blue":
        return "info"
    if chroma <= 2 and c[0] == 255:
        return "card"
    if hue == "gold" and chroma > 24:
        return "gold-tint"
    return "tint-2" if chroma > 34 else "tint"


def ink(c, token):
    if token.startswith(("var(--burgundy", "var(--burgundy-dark")):
        return "accent"
    if token.startswith("var(--ruby"):
        return "ruby"
    tone, hue, chroma, lum = family(c)
    if hue == "green":
        return "ok-ink"
    if hue == "blue":
        return "info-ink"
    if hue == "gold" and chroma > 45:
        return "gold-ink"
    if chroma < 52 or hue == "gold":
        return "soft" if lum > .22 else "ink"
    if lum < .17:
        return "ink"
    if c[0] >= 0x88:
        return "ruby"
    return "accent"


def bg_kind(val):
    """What the rule's own background looks like: 'gold', 'dark', 'light' or None (inherits)."""
    tones = []
    for t in COLOUR.findall(val):
        c = rgb(t)
        if c and c[3] >= .55:
            tones.append(family(c)[0])
    if not tones:
        return None
    for tone in ("gold", "dark", "mid"):
        if tones.count(tone) * 2 >= len(tones):
            return tone
    return "light"


def swap(prop, token, kind):
    if token.startswith("url("):
        return token
    name = re.match(r"var\(--([\w-]+)", token)
    if name and name[1] not in VARS:
        return token
    c = rgb(token)
    if not c:
        return token
    tone = family(c)[0]
    wrap = lambda n: f"var(--d-{n}, {token})"
    if prop.startswith("background"):
        if name:
            return token
        if tone != "light":
            return wrap("gold-tint") if tone == "gold" and kind == "light" else token
        if c[3] < 1:
            return f"rgba(var(--d-veil, {c[0]},{c[1]},{c[2]}), {c[3]:g})" if c[3] >= .6 else token
        return wrap(surface(c))
    if prop in ("color", "fill", "stroke") or prop.startswith("text-decoration"):
        if name and name[1] in ("ivory", "card", "peach", "line"):
            return wrap("on")                       # light text on a dark box stays light
        if kind in ("gold", "mid", "dark") and prop in ("color", "fill", "stroke"):
            if name and name[1] in ("ink", "muted", "gold-text"):
                return wrap("on-gold") if kind != "dark" else token
            return token
        if name and name[1] in SELF_THEMED | {"gold"}:
            return token
        if tone in ("light", "gold") or c[3] < .5 or family(c)[3] > .62:
            return token
        return wrap(ink(c, token))
    if name and name[1] in SELF_THEMED | {"gold"}:
        return token
    if prop == "box-shadow":
        return wrap("ring") if tone == "light" and c[3] == 1 else token
    # borders and outlines
    if c[3] < 1:
        return token
    if tone == "light" or (tone == "mid" and family(c)[3] > .72 and family(c)[2] < 60):
        return wrap("line")
    if tone == "dark" and kind not in ("dark", "gold"):
        return wrap(ink(c, token))
    return token


def rewrite(body, found):
    plain = VEILED.sub(r"rgba(\1,", WRAPPED.sub(r"\1", body))
    kind = None
    for m in DECL.finditer(plain):
        if m["prop"].startswith("background"):
            kind = bg_kind(m["val"]) or kind

    def one(m):
        held = []

        def hold(x):
            held.append(x[0])
            return f"\0{len(held) - 1}\0"
        val = re.sub(r"rgba\(var\(--d-veil[^)]*\)[^)]*\)", hold, WRAPPED.sub(hold, m["val"]))

        def sw(t):
            new = swap(m["prop"], t[0], kind)
            if new != t[0]:
                found.append((m["prop"], t[0], new))
            return new
        val = COLOUR.sub(sw, val)
        return m["head"] + re.sub("\0(\\d+)\0", lambda x: held[int(x[1])], val)
    return DECL.sub(one, body)


def css(text, found):
    parts = re.split(r"(/\*.*?\*/)", text, flags=re.S)
    keep = [p for p in parts if p.startswith("/*")]
    text = "".join("\1" if p.startswith("/*") else p for p in parts)

    def block(m):
        return m[0] if re.search(r":root\s*$", m[1]) else m[1] + "{" + rewrite(m[2], found) + "}"
    text = re.sub(r"([^{}]*)\{([^{}]*)\}", block, text)
    it = iter(keep)
    return re.sub("\1", lambda _: next(it), text)


def html(text, found):
    text = re.sub(r"(<style[^>]*>)(.*?)(</style>)", lambda m: m[1] + css(m[2], found) + m[3], text, flags=re.S)
    return re.sub(r'(\sstyle=")([^"{}]*)(")', lambda m: m[1] + rewrite(m[2], found) + m[3], text)


def main(check):
    left = 0
    for path in CSS + HTML:
        old, found = path.read_text(encoding="utf-8"), []
        new = (css if path.suffix == ".css" else html)(old, found)
        if new != old:
            left += len(found)
            print(f"{path.relative_to(ROOT)}: {len(found)}")
            if check:
                for prop, a, b in found:
                    print(f"    {prop}: {a}  ->  {b}")
            else:
                path.write_text(new, encoding="utf-8")
    print("Nothing to do." if not left else f"{left} colours {'need a token' if check else 'updated'}.")
    return 1 if check and left else 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv))
