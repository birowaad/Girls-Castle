"""accessibility mode, PDF text versions, voice-room time, weekly goal and member titles

Revision ID: c4e8a1d2f7b3
Revises: b7f3c2a91d40
Create Date: 2026-12-16 06:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'c4e8a1d2f7b3'
down_revision = 'b7f3c2a91d40'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('a11y_mode', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('weekly_goal_minutes', sa.Integer(), server_default='60', nullable=False))
        batch_op.add_column(sa.Column('rank', sa.String(length=20), nullable=True))
    with op.batch_alter_table('lesson_files', schema=None) as batch_op:
        batch_op.add_column(sa.Column('text', sa.Text(), nullable=True))
    op.create_table('voice_sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('room_id', sa.Integer(), nullable=True),
    sa.Column('sid', sa.String(length=32), nullable=False),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('last_beat', sa.DateTime(), nullable=False),
    sa.Column('muted_since', sa.DateTime(), nullable=True),
    sa.Column('seconds', sa.Integer(), server_default='0', nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_voice_sessions_user', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['room_id'], ['practice_rooms.id'], name='fk_voice_sessions_room', ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('voice_sessions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_voice_sessions_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_voice_sessions_room_id'), ['room_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_voice_sessions_sid'), ['sid'], unique=False)
        batch_op.create_index(batch_op.f('ix_voice_sessions_started_at'), ['started_at'], unique=False)


def downgrade():
    with op.batch_alter_table('voice_sessions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_voice_sessions_started_at'))
        batch_op.drop_index(batch_op.f('ix_voice_sessions_sid'))
        batch_op.drop_index(batch_op.f('ix_voice_sessions_room_id'))
        batch_op.drop_index(batch_op.f('ix_voice_sessions_user_id'))
    op.drop_table('voice_sessions')
    with op.batch_alter_table('lesson_files', schema=None) as batch_op:
        batch_op.drop_column('text')
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('rank')
        batch_op.drop_column('weekly_goal_minutes')
        batch_op.drop_column('a11y_mode')
