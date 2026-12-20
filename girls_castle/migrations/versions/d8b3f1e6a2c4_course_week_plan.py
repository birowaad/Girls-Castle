"""Course weekly plan: lesson week/day/slot, due date and voice recording; recordings on lesson progress

Revision ID: d8b3f1e6a2c4
Revises: c4e7a2d9f5b3
Create Date: 2026-12-20 19:30:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'd8b3f1e6a2c4'
down_revision = 'c4e7a2d9f5b3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('lessons', schema=None) as batch_op:
        batch_op.add_column(sa.Column('week_no', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('weekday', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('slot', sa.String(length=12), nullable=True))
        batch_op.add_column(sa.Column('due_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('record_seconds', sa.Integer(), nullable=True))
    with op.batch_alter_table('lesson_progress', schema=None) as batch_op:
        batch_op.add_column(sa.Column('audio_key', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('audio_store', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('audio_seconds', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('is_late', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('programs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('week_plan', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('programs', schema=None) as batch_op:
        batch_op.drop_column('week_plan')
    with op.batch_alter_table('lesson_progress', schema=None) as batch_op:
        batch_op.drop_column('is_late')
        batch_op.drop_column('audio_seconds')
        batch_op.drop_column('audio_store')
        batch_op.drop_column('audio_key')
    with op.batch_alter_table('lessons', schema=None) as batch_op:
        batch_op.drop_column('record_seconds')
        batch_op.drop_column('due_at')
        batch_op.drop_column('slot')
        batch_op.drop_column('weekday')
        batch_op.drop_column('week_no')
