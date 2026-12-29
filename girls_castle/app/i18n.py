"""Centralized dictionary-based internationalization (English / Arabic).

Translations live in app/translations/<lang>.json. Templates call t("key", name=...).
Language resolution order: logged-in user's preference -> session -> cookie -> default.
"""
import json
import os
from datetime import date, datetime

from flask import current_app, request, session, g
from flask_login import current_user

_DICTS = {}
RTL_LANGS = {"ar"}
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
EN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def load_translations(app):
    folder = os.path.join(app.root_path, "translations")
    for lang in app.config["LANGUAGES"]:
        with open(os.path.join(folder, f"{lang}.json"), encoding="utf-8") as fh:
            _DICTS[lang] = json.load(fh)


def get_locale():
    if getattr(g, "lang", None):
        return g.lang
    langs = current_app.config["LANGUAGES"]
    lang = None
    if current_user and current_user.is_authenticated:
        lang = current_user.preferred_language
    lang = lang or session.get("lang") or request.cookies.get("lang")
    if lang not in langs:
        lang = current_app.config["DEFAULT_LANGUAGE"]
    g.lang = lang
    return lang


def translate(key, lang=None, **params):
    lang = lang or get_locale()
    if f"{key}@month" in _DICTS.get("en", {}):     # texts that promise the free week, while new accounts get a month
        from .free_month import is_open
        key = f"{key}@month" if is_open() else key
    text = _DICTS.get(lang, {}).get(key) or _DICTS.get("en", {}).get(key) or key
    if params:
        try:
            text = text.format(**params)
        except (KeyError, IndexError):
            pass
    return text


def format_date(value, with_time=False, lang=None):
    if not value:
        return ""
    lang = lang or get_locale()
    months = AR_MONTHS if lang == "ar" else EN_MONTHS
    text = f"{value.day} {months[value.month - 1]} {value.year}"
    if with_time and isinstance(value, datetime):
        text += f" · {value.strftime('%H:%M')}"
    return text


def format_months(count, lang=None):
    """Return the correctly inflected month phrase for a count and language.
    English: "1 month" / "2 months". Arabic: "شهر واحد" / "شهران" / "3 أشهر"."""
    lang = lang or get_locale()
    if lang == "ar":
        if count == 1:
            return "شهر واحد"
        if count == 2:
            return "شهران"
        if 3 <= count <= 10:
            return f"{count} أشهر"
        return f"{count} شهر"
    if count == 1:
        return "1 month"
    return f"{count} months"


def format_period(days, lang=None):
    """A number of days said in months, to the nearest half: 90 -> "3 months" / "3 أشهر",
    45 -> "a month and a half" / "شهر ونصف"."""
    lang = lang or get_locale()
    halves = max(1, round(days / 15))
    months, half = divmod(halves, 2)
    if not half:
        return format_months(months, lang)
    if lang == "ar":
        return "نصف شهر" if not months else "شهر ونصف" if months == 1 else f"{format_months(months, lang)} ونصف"
    return "half a month" if not months else "a month and a half" if months == 1 else f"{months} and a half months"


def template_helpers():
    lang = get_locale()
    return {
        "t": translate,
        "lang": lang,
        "text_dir": "rtl" if lang in RTL_LANGS else "ltr",
        "other_lang": "ar" if lang == "en" else "en",
        "tr": lambda obj, field: obj.t(field, lang) if obj is not None else "",
        "fdate": format_date,
        "format_period": format_period,
        "today": date.today(),
    }
