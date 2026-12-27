"""member's choice: show her course progress to her classmates (off until she turns it on)

Revision ID: d7b2f5a8c3e1
Revises: c4f7a2e9d1b6
Create Date: 2026-12-27 10:10:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'd7b2f5a8c3e1'
down_revision = 'c4f7a2e9d1b6'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('show_progress', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('show_progress')
