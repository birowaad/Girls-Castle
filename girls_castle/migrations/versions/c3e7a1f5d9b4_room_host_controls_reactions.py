"""Practice rooms: the host runs the microphones and the comments, quick reactions, a pinned comment

Revision ID: c3e7a1f5d9b4
Revises: a9d2e7c4b8f1
Create Date: 2026-12-26 18:30:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'c3e7a1f5d9b4'
down_revision = 'a9d2e7c4b8f1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'room_limits',
        sa.Column('room_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('mic', sa.Boolean(), nullable=True),
        sa.Column('quiet', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(['room_id'], ['practice_rooms.id'], name='fk_room_limits_room', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_room_limits_user', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('room_id', 'user_id'))
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.add_column(sa.Column('mics_locked', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_pinned', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('react', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('react_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.drop_column('react_at')
        batch_op.drop_column('react')
    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.drop_column('is_pinned')
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.drop_column('mics_locked')
    op.drop_table('room_limits')
