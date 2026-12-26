"""Rename the weekly "presentation" task to "summary" (الملخص)

Revision ID: c8d2f5a1e7b4
Revises: c4e8a1f6d3b7
Create Date: 2026-12-26 15:00:00

Data only: titles and texts already saved for course lessons, course modules, the course rooms and members'
notifications. The Arabic loanword (برزنتيشن and its spellings) is replaced wherever it appears in them. English is
replaced only where it names the task ("Week 3 presentation", "Presentation: my city"), so a sentence or a lesson
such as "Presentation skills" is left alone. The internal slot value ("presentation") does not change.
"""
import re

from alembic import op
import sqlalchemy as sa


revision = 'c8d2f5a1e7b4'
down_revision = 'c4e8a1f6d3b7'
branch_labels = None
depends_on = None

AR = re.compile("بري?زي?نتي?شي?ن")                                     # keeps ال / لل / the plural ات around it
WEEK = re.compile(r"\bWeek (\d+) presentation\b")                      # the title the weekly plan writes
NAMED = re.compile(r"(^|\btitle(?:_ar)?=)Presentation(?=\s*(?:\d|[:\-–—·|]|$))")   # typed by hand

TITLES = ("title_ar", "title_en")


def rename(text, title=True):
    text = AR.sub("ملخص", text)
    if title:
        text = NAMED.sub(r"\1Summary", WEEK.sub(r"Week \1 summary", text))
    return text


def _update(conn, table, columns, where="1 = 1"):
    rows = conn.execute(sa.text(f"SELECT id, {', '.join(columns)} FROM {table} WHERE {where}")).mappings().all()
    for row in rows:
        new = {c: rename(row[c], title=not c.startswith("body")) for c in columns if row[c]}
        new = {c: v for c, v in new.items() if v != row[c]}
        if new:
            sets = ", ".join(f"{c} = :{c}" for c in new)
            conn.execute(sa.text(f"UPDATE {table} SET {sets} WHERE id = :id"), {**new, "id": row["id"]})


def upgrade():
    conn = op.get_bind()
    _update(conn, "lessons", TITLES + ("body_ar", "body_en"))
    _update(conn, "course_modules", TITLES)
    # course rooms are found again by their lesson's title, so they change together
    _update(conn, "practice_rooms", ("title",), "kind IN ('pair', 'live')")
    _update(conn, "notifications", ("params",),
            "params LIKE '%برز%' OR params LIKE '%بريز%' OR params LIKE '%resentation%'")


def downgrade():
    # No-op: "ملخص" / "Summary" can also be words staff typed themselves, so a reverse rename could change them.
    pass
