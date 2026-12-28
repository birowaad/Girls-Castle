"""First mark for weekly summaries: the video's key ideas and one review per recording

Revision ID: c9e5a2d7f1b4
Revises: a7c3e9f1b5d2
Create Date: 2026-12-28 02:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'c9e5a2d7f1b4'
down_revision = 'a7c3e9f1b5d2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'summary_guides',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('lesson_id', sa.Integer(), nullable=False),
        sa.Column('source', sa.Text(), nullable=True),
        sa.Column('ideas', sa.Text(), nullable=True),
        sa.Column('approved', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['lesson_id'], ['lessons.id'], name='fk_summary_guides_lesson', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('lesson_id'))
    op.create_table(
        'summary_reviews',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('progress_id', sa.Integer(), nullable=False),
        sa.Column('audio_key', sa.String(length=80), nullable=False),
        sa.Column('guide_version', sa.Integer(), nullable=False),
        sa.Column('state', sa.String(length=8), nullable=False),
        sa.Column('reason', sa.String(length=12), nullable=True),
        sa.Column('score', sa.Integer(), nullable=True),
        sa.Column('copied', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('transcript', sa.Text(), nullable=True),
        sa.Column('result', sa.Text(), nullable=True),
        sa.Column('tries', sa.Integer(), server_default='0', nullable=False),
        sa.Column('next_try_at', sa.DateTime(), nullable=False),
        sa.Column('claimed_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['progress_id'], ['lesson_progress.id'], name='fk_summary_reviews_progress', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('progress_id'))
    op.create_index('ix_summary_reviews_state', 'summary_reviews', ['state'])


def downgrade():
    op.drop_index('ix_summary_reviews_state', table_name='summary_reviews')
    op.drop_table('summary_reviews')
    op.drop_table('summary_guides')
