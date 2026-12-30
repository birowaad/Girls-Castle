"""wall of honour: a course student's consent to show her practice hours too

Revision ID: d4a8e1c7f2b5
Revises: c3f9a6d1b8e4
Create Date: 2026-12-30 08:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'd4a8e1c7f2b5'
down_revision = 'c3f9a6d1b8e4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('show_hours', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade():
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.drop_column('show_hours')
