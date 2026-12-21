"""Rename the "Listen & say it aloud" event format to "Shadowing"

Revision ID: f3a7c1d9e5b2
Revises: e2c6a9f4b8d1
Create Date: 2026-12-21 15:40:00

Data only: updates titles/descriptions of event templates, events and their rooms that still use the
old wording (English or Arabic). Rows staff renamed to something else are left alone.
"""
from alembic import op
import sqlalchemy as sa


revision = 'f3a7c1d9e5b2'
down_revision = 'e2c6a9f4b8d1'
branch_labels = None
depends_on = None

OLD_DESC = "We listen to a short clip together, then repeat it aloud to work on rhythm and pronunciation."
NEW_DESC = "Shadowing: we play a short clip together and speak along with it to work on rhythm and pronunciation."
TITLES = [("Listen & say it aloud", "Shadowing"), ("Listen & say it", "Shadowing"),
          ("استمعي وردّدي بصوت عالٍ", "شادوينق"), ("استمعي ورددي بصوت عالٍ", "شادوينق"),
          ("استمعي وردّدي", "شادوينق"), ("استمعي ورددي", "شادوينق")]


def _run(pairs, desc_from, desc_to):
    conn = op.get_bind()
    for table in ("event_templates", "events", "practice_rooms"):
        for old, new in pairs:
            conn.execute(sa.text(f"UPDATE {table} SET title = :new WHERE title = :old"), {"old": old, "new": new})
    for table in ("event_templates", "events"):
        conn.execute(sa.text(f"UPDATE {table} SET description = :new WHERE description = :old"),
                     {"old": desc_from, "new": desc_to})


def upgrade():
    _run(TITLES, OLD_DESC, NEW_DESC)


def downgrade():
    # No-op: "Shadowing" is also the real title of the Tower 2 Shadowing course sessions, so a reverse rename
    # could touch rows this migration never changed.
    pass
