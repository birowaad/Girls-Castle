"""course tasks the platform checks by itself: lesson questions + pass mark, her score and attempts

Revision ID: e4a7c2f9b1d6
Revises: d2f5b8c1e4a7
Create Date: 2026-12-19 20:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'e4a7c2f9b1d6'
down_revision = 'd2f5b8c1e4a7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('lessons') as batch_op:
        batch_op.add_column(sa.Column('quiz', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('pass_pct', sa.Integer(), nullable=True))
    with op.batch_alter_table('lesson_progress') as batch_op:
        batch_op.add_column(sa.Column('score', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'))
        batch_op.add_column(sa.Column('answers', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('lesson_progress') as batch_op:
        batch_op.drop_column('answers')
        batch_op.drop_column('attempts')
        batch_op.drop_column('score')
    with op.batch_alter_table('lessons') as batch_op:
        batch_op.drop_column('pass_pct')
        batch_op.drop_column('quiz')
