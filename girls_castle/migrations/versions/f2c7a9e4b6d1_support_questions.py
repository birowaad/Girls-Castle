"""Questions members send to the team from Dalila, and the answers the team teaches her (app/companion/support.py).

Revision ID: f2c7a9e4b6d1
Revises: d4a8e1c7f2b5
Create Date: 2027-01-02 13:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'f2c7a9e4b6d1'
down_revision = 'd4a8e1c7f2b5'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'support_questions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('page', sa.String(length=120), nullable=True),
        sa.Column('source', sa.String(length=10), server_default='site', nullable=False),
        sa.Column('status', sa.String(length=10), server_default='open', nullable=False),
        sa.Column('answer', sa.Text(), nullable=True),
        sa.Column('answered_by_id', sa.Integer(), nullable=True),
        sa.Column('answered_at', sa.DateTime(), nullable=True),
        sa.Column('taught', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('general', sa.String(length=200), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_support_questions_user', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['answered_by_id'], ['users.id'], name='fk_support_questions_answered_by', ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('support_questions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_support_questions_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_support_questions_status'), ['status'], unique=False)


def downgrade():
    op.drop_table('support_questions')
