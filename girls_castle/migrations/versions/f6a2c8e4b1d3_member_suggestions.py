"""members' improvement suggestions (mirrored to GitHub issues); also joins the two heads from #55 and #56

Revision ID: f6a2c8e4b1d3
Revises: e4a7c2f9b1d6, e4c7a2f9b1d6
Create Date: 2026-12-20 02:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'f6a2c8e4b1d3'
down_revision = ('e4a7c2f9b1d6', 'e4c7a2f9b1d6')
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('suggestions',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('category', sa.String(length=12), nullable=False),
                    sa.Column('area', sa.String(length=12), nullable=False),
                    sa.Column('title', sa.String(length=120), nullable=False),
                    sa.Column('body', sa.Text(), nullable=False),
                    sa.Column('importance', sa.Integer(), nullable=True),
                    sa.Column('status', sa.String(length=10), server_default='pending', nullable=False),
                    sa.Column('admin_note', sa.Text(), nullable=True),
                    sa.Column('reviewed_by_id', sa.Integer(), nullable=True),
                    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
                    sa.Column('issue_number', sa.Integer(), nullable=True),
                    sa.Column('issue_url', sa.String(length=255), nullable=True),
                    sa.Column('sync_error', sa.String(length=255), nullable=True),
                    sa.Column('created_at', sa.DateTime(), nullable=False),
                    sa.Column('updated_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_suggestions_user_id'),
                    sa.ForeignKeyConstraint(['reviewed_by_id'], ['users.id'], name='fk_suggestions_reviewed_by_id'),
                    sa.PrimaryKeyConstraint('id'))
    with op.batch_alter_table('suggestions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_suggestions_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_suggestions_status'), ['status'], unique=False)


def downgrade():
    with op.batch_alter_table('suggestions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_suggestions_status'))
        batch_op.drop_index(batch_op.f('ix_suggestions_user_id'))
    op.drop_table('suggestions')
