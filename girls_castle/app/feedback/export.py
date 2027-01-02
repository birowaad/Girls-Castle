"""The feedback report as Excel and PDF, in the language of the page. It may be passed around, so it holds totals only:
no names, no written answers, and nothing about a group with fewer answers than the admin's minimum."""
import io
import os

from ..i18n import format_date, get_locale, translate as t
from ..models.base import utcnow
from .questions import PARTS

FONTS = os.path.join(os.path.dirname(__file__), "fonts")
CHOICES = ("hard", "gains", "needs", "help", "goal", "experience")      # the questions reported as counts of choices


def _name(batch):
    return f"{batch.program.t('name', get_locale())} · {batch.name}"


def _dash(value, suffix=""):
    return "—" if value is None else f"{value}{suffix}"


def _signed(value):
    """+12 or -12, with the sign on the left also inside Arabic text."""
    return "—" if value is None else f"\u200e{value:+g}"


def _totals(s):
    n = s["nps"]
    return [(t("cfb.s_answers"), t("cfb.x_of", n=s["n"], total=s["eligible"])), (t("cfb.s_rate"), _dash(s["rate"], "%")),
            (t("cfb.s_before"), _dash(s["before"])), (t("cfb.s_after"), _dash(s["after"])),
            (t("cfb.s_change"), _signed(s["change"])), (t("cfb.s_pairs"), s["pairs"]),
            (t("cfb.s_improved"), t("cfb.x_of", n=s["improved"], total=s["pairs"])), (t("cfb.s_nps"), _signed(n["score"])),
            (t("cfb.s_nps_split"), t("cfb.nps_split", up=n["promoters"], mid=n["passives"], down=n["detractors"])),
            (t("cfb.s_unsolved"), s["unsolved"])]


def _enough(s, cfg):
    return s["n"] >= cfg["min_answers"]


def _batch_rows(per, cfg):
    """Header and one row per batch; the numbers of a batch with too few answers are left out."""
    head = [t("cfb.batch"), t("cfb.trainer"), t("cfb.s_answers"), t("cfb.s_eligible"), t("cfb.s_rate") + " %", t("cfb.s_before"),
            t("cfb.s_after"), t("cfb.s_change"), t("cfb.s_nps")] + [t(f"cfb.o.parts.{p}") for p in PARTS]
    rows = []
    for x in per:
        s, b = x["s"], x["batch"]
        row = [_name(b), b.instructor.display_name if b.instructor else "", s["n"], s["eligible"], s["rate"]]
        row += [s["before"], s["after"], s["change"], s["nps"]["score"]] + [p["avg"] for p in s["parts"]] if _enough(s, cfg) \
            else [None] * (4 + len(PARTS))
        rows.append(row)
    return head, rows


def _cell(value):
    """A course or trainer name must never run as a formula in Excel."""
    return "'" + value if isinstance(value, str) and value[:1] in ("=", "+", "-", "@") else value


def xlsx(s, per, cfg):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    first = wb.active
    sheets = [(first, t("cfb.x_summary"), [t("cfb.x_indicator"), t("cfb.x_value")], [(k, v) for k, v in _totals(s)] if _enough(s, cfg) else [])]
    head, rows = _batch_rows(per, cfg)
    sheets.append((wb.create_sheet(), t("cfb.compare"), head, rows))
    if _enough(s, cfg):
        sheets.append((wb.create_sheet(), t("cfb.parts_title"), [t("cfb.x_part"), t("cfb.x_avg"), t("cfb.s_answers")],
                       [(t(f"cfb.o.parts.{p['key']}"), p["avg"], p["n"]) for p in s["parts"]]))
        for key in CHOICES:
            sheets.append((wb.create_sheet(), t(f"cfb.x_{key}"), [t(f"cfb.q.{key}"), t("cfb.x_count"), "%"],
                           [(t(f"cfb.o.{key}.{o['key']}"), o["n"], o["pct"]) for o in s[key]]))
    for ws, title, head, rows in sheets:
        ws.title = title[:31]
        ws.sheet_view.rightToLeft = get_locale() == "ar"
        ws.append([_cell(h) for h in head])
        for r in rows:
            ws.append([_cell(c.replace("\u200e", "") if isinstance(c, str) else c) for c in r])
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="800008")
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(48, max(12, max(len(str(c.value or "")) for c in col) + 2))
        ws.freeze_panes = "A2"
    first.append([])
    for line in _notes(s, cfg):
        first.append([line])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _notes(s, cfg):
    out = [t("cfb.report_note", n=cfg["min_answers"]), t("cfb.report_date", date=format_date(utcnow()))]
    return out if _enough(s, cfg) else [t("cfb.too_few", n=s["n"], min=cfg["min_answers"])] + out


def pdf(s, per, cfg):
    from fpdf import FPDF
    rtl = get_locale() == "ar"
    start, end = ("R", "L") if rtl else ("L", "R")
    wine, ink, gold, tint = (128, 0, 8), (74, 16, 26), (198, 154, 82), (248, 228, 220)

    class Report(FPDF):
        def footer(self):
            self.set_y(-14)
            self.set_font("Tajawal", "", 8)
            self.set_text_color(*ink)
            self.cell(0, 6, f"Girls' Castle · {self.page_no()}", align="C")

    d = Report(format="A4")
    d.add_font("Tajawal", "", os.path.join(FONTS, "Tajawal-400.ttf"))
    d.add_font("Tajawal", "B", os.path.join(FONTS, "Tajawal-700.ttf"))
    d.set_text_shaping(True, direction="rtl" if rtl else "ltr", script="arab" if rtl else "latn")
    d.set_margins(15, 15)
    d.set_auto_page_break(True, 18)
    d.add_page()
    wide = d.epw

    def line(text, size=10, bold=False, colour=ink, h=6):
        d.set_font("Tajawal", "B" if bold else "", size)
        d.set_text_color(*colour)
        d.set_x(d.l_margin)
        d.multi_cell(wide, h, str(text), align=start, new_x="LMARGIN", new_y="NEXT")

    def title(text, room=40):
        if d.get_y() + room > d.h - 18:
            d.add_page()
        d.ln(4)
        line(text, 13, True, wine, 8)
        d.set_draw_color(*gold)
        d.line(d.l_margin, d.get_y(), d.l_margin + wide, d.get_y())
        d.ln(2)

    def bar(label, value, top, shown):
        """A label, its value, and a bar that starts on the reading side."""
        if d.get_y() + 12 > d.h - 18:
            d.add_page()
        y = d.get_y()
        d.set_font("Tajawal", "", 9.5)
        d.set_text_color(*ink)
        d.set_xy(d.l_margin + (30 if rtl else 0), y)
        d.cell(wide - 30, 5.5, label, align=start)
        d.set_xy(d.l_margin + (0 if rtl else wide - 30), y)
        d.cell(30, 5.5, shown, align=end)
        d.set_fill_color(*tint)
        d.rect(d.l_margin, y + 6, wide, 2, "F")
        w = wide * (value or 0) / top
        if w:
            d.set_fill_color(*wine)
            d.rect(d.l_margin + (wide - w if rtl else 0), y + 6, w, 2, "F")
        d.set_y(y + 10.5)

    line(t("cfb.report_title"), 18, True, wine, 10)
    for x in _notes(s, cfg):
        line(x, 9, h=5)
    if per:
        line(" · ".join(_name(x["batch"]) for x in per[:6]) + (" …" if len(per) > 6 else ""), 9.5, True)
    if _enough(s, cfg):
        title(t("cfb.x_summary"))
        for label, value in _totals(s):
            y = d.get_y()
            d.set_font("Tajawal", "", 10)
            d.set_text_color(*ink)
            d.set_xy(d.l_margin + (80 if rtl else 0), y)
            d.cell(wide - 80, 6.5, label, align=start)
            d.set_font("Tajawal", "B", 10)
            d.set_xy(d.l_margin + (0 if rtl else wide - 80), y)
            d.cell(80, 6.5, str(value), align=end)
            d.set_y(y + 6.5)
        title(t("cfb.parts_title"))
        for p in s["parts"]:
            bar(t(f"cfb.o.parts.{p['key']}"), p["avg"], 5, f"\u200e{_dash(p['avg'])} / 5\u200e")
        for key in ("hard", "gains", "needs"):
            title(t(f"cfb.x_{key}"))
            for o in s[key]:
                bar(t(f"cfb.o.{key}.{o['key']}"), o["pct"], 100, f"{o['pct']}% ({o['n']})")
    title(t("cfb.compare"))
    for x in per:
        b = x["s"]
        line(_name(x["batch"]), 10.5, True)
        line(" · ".join([t("cfb.x_of_answers", n=b["n"], total=b["eligible"])] + (
            [f"{t('cfb.s_change')} {_signed(b['change'])}", f"{t('cfb.s_nps')} {_signed(b['nps']['score'])}"] if _enough(b, cfg)
            else [t("cfb.few_hidden", min=cfg["min_answers"])])), 9.5)
        d.ln(1)
    return bytes(d.output())
