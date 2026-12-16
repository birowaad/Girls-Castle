"""timed live rooms: room length and end time, and when each member last had the room open

Revision ID: c2d5e8f1a4b7
Revises: d4a7c1e5b9f2
Create Date: 2026-12-16 13:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'c2d5e8f1a4b7'
down_revision = 'd4a7c1e5b9f2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.add_column(sa.Column('duration_minutes', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('ends_at', sa.DateTime(), nullable=True))
        batch_op.create_index(batch_op.f('ix_practice_rooms_ends_at'), ['ends_at'], unique=False)
    with op.batch_alter_table('room_members', schema=None) as batch_op:
        batch_op.add_column(sa.Column('last_seen', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('room_members', schema=None) as batch_op:
        batch_op.drop_column('last_seen')
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_practice_rooms_ends_at'))
        batch_op.drop_column('ends_at')
        batch_op.drop_column('duration_minutes')
