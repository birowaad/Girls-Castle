"""The weekly "presentation" task is called الملخص / Summary: the data migration for what was already saved."""
import importlib.util
import json
from pathlib import Path

import sqlalchemy as sa

ROOT = Path(__file__).resolve().parent.parent


def _migration():
    path = ROOT / "migrations" / "versions" / "c8d2f5a1e7b4_rename_presentation_to_summary.py"
    spec = importlib.util.spec_from_file_location("rename_presentation", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_old_name_is_gone_from_the_wording():
    assert "برزنتيشن" not in (ROOT / "app" / "translations" / "ar.json").read_text("utf-8")
    en = json.loads((ROOT / "app" / "translations" / "en.json").read_text("utf-8"))
    assert en["slot.presentation"] == "Summary"


def test_saved_rows_are_renamed_and_others_left_alone(monkeypatch):
    mod = _migration()
    with sa.create_engine("sqlite://").begin() as conn:
        for ddl in ("lessons (id INTEGER, title_ar TEXT, title_en TEXT, body_ar TEXT, body_en TEXT)",
                    "course_modules (id INTEGER, title_ar TEXT, title_en TEXT)",
                    "practice_rooms (id INTEGER, kind TEXT, title TEXT)",
                    "notifications (id INTEGER, params TEXT)"):
            conn.execute(sa.text("CREATE TABLE " + ddl))
        add = sa.text("INSERT INTO lessons VALUES (:i, :a, :e, :b, :b)")
        conn.execute(add, [
            {"i": 1, "a": "برزنتيشن الأسبوع 2: My job", "e": "Week 2 presentation: My job", "b": "سجلي البرزنتيشن"},
            {"i": 2, "a": "بريزنتيشن: مدينتي", "e": "Presentation: my city", "b": None},
            {"i": 3, "a": "مهارات العرض", "e": "Presentation skills", "b": "Give a presentation"}])
        conn.execute(sa.text("INSERT INTO practice_rooms VALUES (1, 'live', 'مراجعة البرزنتيشن'), (2, 'open', 'برزنتيشن')"))
        conn.execute(sa.text("INSERT INTO notifications VALUES (1, 'title=Week 2 presentation|title_ar=برزنتيشن الأسبوع 2'),"
                             " (2, 'title=Presentation|title_ar=x')"))
        monkeypatch.setattr(mod.op, "get_bind", lambda: conn, raising=False)
        mod.upgrade()
        mod.upgrade()    # running it again changes nothing more
        rows = [tuple(r) for r in conn.execute(sa.text("SELECT title_ar, title_en, body_ar FROM lessons ORDER BY id"))]
        assert rows == [("ملخص الأسبوع 2: My job", "Week 2 summary: My job", "سجلي الملخص"),
                        ("ملخص: مدينتي", "Summary: my city", None),
                        ("مهارات العرض", "Presentation skills", "Give a presentation")]
        assert list(conn.execute(sa.text("SELECT title FROM practice_rooms ORDER BY id")).scalars()) == ["مراجعة الملخص", "برزنتيشن"]
        assert list(conn.execute(sa.text("SELECT params FROM notifications ORDER BY id")).scalars()) == [
            "title=Week 2 summary|title_ar=ملخص الأسبوع 2", "title=Summary|title_ar=x"]
