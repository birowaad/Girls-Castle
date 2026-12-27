"""events and daily templates only for paid-course students

Revision ID: f4d8b1c6a3e9
Revises: e1c6a9d4b7f3
Create Date: 2026-12-27 22:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'f4d8b1c6a3e9'
down_revision = 'e1c6a9d4b7f3'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('events', 'event_templates'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('access', sa.String(length=8), nullable=True))


def downgrade():
    for table in ('event_templates', 'events'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('access')
