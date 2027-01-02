"""Every number on the feedback pages and in the reports, each with the count of answers behind it.

Only sent surveys count, and only the latest one of a student for a batch (an admin can let her send it again).
"""
from collections import Counter

from .questions import EVERY, FIXABLE, PARTS, WEEK

# settings the admin can change on the feedback page: key -> (default, smallest, largest)
SETTINGS = {
    "min_done": (50, 0, 100),        # % of the course's lessons done for "she finished the course"
    "min_answers": (3, 1, 50),       # an average or a share is judged only from this many answers
    "part_low": (3.5, 1, 5),         # a component below this average
    "problem_share": (30, 1, 100),   # % of students who met the same fixable difficulty
    "unhappy_share": (25, 1, 100),   # % of detractors (0-6)
    "unsolved": (1, 1, 50),          # students whose problem was solved late or not at all
}


def settings():
    from ..models import SiteSetting
    saved = {s.key: s.value for s in SiteSetting.query.filter(SiteSetting.key.in_([f"cfb_{k}" for k in SETTINGS]))}
    out = {}
    for key, (default, lo, hi) in SETTINGS.items():
        try:
            out[key] = max(lo, min(hi, type(default)(saved.get(f"cfb_{key}", default))))
        except (TypeError, ValueError):
            out[key] = default
    return out


def save_settings(values):
    """values: {key: text typed by the admin}. Something that is not a number leaves that setting as it was."""
    import math
    from ..extensions import db
    from ..models import SiteSetting
    for key, (default, lo, hi) in SETTINGS.items():
        try:
            n = float(values.get(key))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(n):
            continue
        n = type(default)(max(lo, min(hi, n)))
        row = db.session.get(SiteSetting, f"cfb_{key}")
        if row is None:
            db.session.add(SiteSetting(key=f"cfb_{key}", value=str(n)))
        else:
            row.value = str(n)


def mean(values, digits=1):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values) + 1e-9, digits) if values else None


def share(part, whole):
    return round(100 * part / whole) if whole else None


def nps(marks):
    """{"score", "promoters", "passives", "detractors" (counts), "n"}: % of 9-10 minus % of 0-6, or None without answers."""
    marks = [m for m in marks if m is not None]
    up, down = sum(m >= 9 for m in marks), sum(m <= 6 for m in marks)
    return {"n": len(marks), "promoters": up, "detractors": down, "passives": len(marks) - up - down,
            "score": round(100 * (up - down) / len(marks)) if marks else None}


def _counts(rows, key):
    """[{key, n, pct}] of a question's choices, most chosen first; pct is of all the surveys."""
    c = Counter(o for d in rows for o in (d.get(key) if isinstance(d.get(key), list) else [d.get(key)]) if o)
    out = [{"key": o, "n": c[o], "pct": share(c[o], len(rows)) or 0} for o in EVERY[key]["options"]]
    return sorted(out, key=lambda x: -x["n"])


def summarise(rows, eligible=0):
    """rows: the answer dicts of the surveys (questions.from_rows). eligible: how many students could have sent one."""
    pairs = [(d["before"], d["after"]) for d in rows if d.get("before") is not None and d.get("after") is not None]
    parts = [{"key": p, "avg": mean([(d.get("parts") or {}).get(p) for d in rows], 2),
              "n": sum((d.get("parts") or {}).get(p) is not None for d in rows)} for p in PARTS]
    return {
        "n": len(rows), "eligible": eligible, "rate": share(len(rows), eligible),
        "pairs": len(pairs), "before": mean([b for b, _ in pairs]), "after": mean([a for _, a in pairs]),
        "change": mean([a - b for b, a in pairs]),
        "improved": sum(a > b for b, a in pairs), "same": sum(a == b for b, a in pairs), "less": sum(a < b for b, a in pairs),
        "parts": parts, "best_parts": sorted([p for p in parts if p["avg"] is not None], key=lambda p: -p["avg"]),
        "experience": _counts(rows, "experience"), "goal": _counts(rows, "goal"), "gains": _counts(rows, "gains"),
        "hard": _counts(rows, "hard"), "help": _counts(rows, "help"), "needs": _counts(rows, "needs"),
        "unsolved": sum(d.get("help") in ("late", "no") for d in rows), "nps": nps([d.get("nps") for d in rows]),
    }


def summarise_week(rows, eligible=0):
    """The week survey about the platform. A part she has not tried (0) is counted apart, never in the average."""
    marks = {p: [(d.get("w_ease") or {}).get(p) for d in rows] for p in WEEK["w_ease"]["options"]}
    ease = [{"key": p, "avg": mean([m for m in ms if m], 2), "n": sum(bool(m) for m in ms), "untried": sum(m == 0 for m in ms)}
            for p, ms in marks.items()]
    pairs = [(d["w_start"], d["w_now"]) for d in rows if d.get("w_start") is not None and d.get("w_now") is not None]
    return {"n": len(rows), "eligible": eligible, "rate": share(len(rows), eligible),
            "ease": sorted(ease, key=lambda p: (p["avg"] is None, p["avg"])),            # the hardest first
            "start": mean([a for a, _ in pairs]), "now": mean([b for _, b in pairs]), "change": mean([b - a for a, b in pairs]),
            **{k: _counts(rows, k) for k in ("w_trouble", "w_late", "w_online", "w_helped", "w_device")}}


def alerts(s, cfg):
    """What needs the team's attention in one batch: [{code, kind, key, value, limit, n}]. n = answers it is built on."""
    out = []

    def add(kind, key, value, limit, n):
        out.append({"code": f"{kind}:{key}" if key else kind, "kind": kind, "key": key, "value": value, "limit": limit, "n": n})
    for p in s["parts"]:
        if p["n"] >= cfg["min_answers"] and p["avg"] < cfg["part_low"]:
            add("part", p["key"], p["avg"], cfg["part_low"], p["n"])
    if s["n"] >= cfg["min_answers"]:
        for h in s["hard"]:
            if h["key"] in FIXABLE and h["pct"] >= cfg["problem_share"]:
                add("problem", h["key"], h["pct"], cfg["problem_share"], s["n"])
        unhappy = share(s["nps"]["detractors"], s["nps"]["n"])
        if unhappy is not None and unhappy >= cfg["unhappy_share"]:
            add("unhappy", None, unhappy, cfg["unhappy_share"], s["nps"]["n"])
    if s["unsolved"] >= cfg["unsolved"]:
        add("unsolved", None, s["unsolved"], cfg["unsolved"], s["n"])
    return out
