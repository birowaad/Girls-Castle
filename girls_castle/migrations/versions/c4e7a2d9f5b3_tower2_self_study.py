"""Tower 2 self-study timer and the first-visit "how studying works" card

Revision ID: c4e7a2d9f5b3
Revises: a9d4f2c7e3b1
Create Date: 2026-12-20 10:30:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'c4e7a2d9f5b3'
down_revision = 'a9d4f2c7e3b1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'study_sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('program_id', sa.Integer(), nullable=False),
        sa.Column('lesson_id', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('ended_at', sa.DateTime(), nullable=True),
        sa.Column('minutes', sa.Integer(), server_default='0', nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_study_sessions_user', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['program_id'], ['programs.id'], name='fk_study_sessions_program', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['lesson_id'], ['lessons.id'], name='fk_study_sessions_lesson', ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('study_sessions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_study_sessions_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_study_sessions_program_id'), ['program_id'], unique=False)
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('t2_intro_seen_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('t2_intro_seen_at')
    with op.batch_alter_table('study_sessions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_study_sessions_program_id'))
        batch_op.drop_index(batch_op.f('ix_study_sessions_user_id'))
    op.drop_table('study_sessions')
