"""Partner call: one partner for the whole week. Pairs of coming days that were made early by the old daily rule are
removed; each day is made again from the week's pairs when it opens (app/courses/partners.py).

Revision ID: a9d4c7e1f6b3
Revises: c1f8a3e6d2b7
Create Date: 2026-12-29 11:00:00
"""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = 'a9d4c7e1f6b3'
down_revision = 'c1f8a3e6d2b7'
branch_labels = None
depends_on = None


def upgrade():
    pairs = sa.table('partner_pairs', sa.column('lesson_id', sa.Integer), sa.column('room_id', sa.Integer))
    lessons = sa.table('lessons', sa.column('id', sa.Integer), sa.column('publish_at', sa.DateTime))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    op.execute(pairs.delete().where(
        pairs.c.room_id.is_(None),
        pairs.c.lesson_id.in_(sa.select(lessons.c.id).where(lessons.c.publish_at > now))))


def downgrade():
    pass
