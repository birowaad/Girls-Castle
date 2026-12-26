"""Partner call: a student whose partner is absent joins another pair of the day

Revision ID: a6d3f9b1c8e2
Revises: d5f8b2a6c1e3
Create Date: 2026-12-26 22:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'a6d3f9b1c8e2'
down_revision = 'd5f8b2a6c1e3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'partner_moves',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('lesson_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('from_pair_id', sa.Integer(), nullable=False),
        sa.Column('to_pair_id', sa.Integer(), nullable=True),
        sa.Column('absent_ids', sa.String(length=40), server_default='', nullable=False),
        sa.Column('moved_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['lesson_id'], ['lessons.id'], name='fk_partner_moves_lesson', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], name='fk_partner_moves_batch', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_partner_moves_user', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['from_pair_id'], ['partner_pairs.id'], name='fk_partner_moves_from', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['to_pair_id'], ['partner_pairs.id'], name='fk_partner_moves_to', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('partner_moves', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_partner_moves_lesson_id'), ['lesson_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_partner_moves_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_partner_moves_user_id'), ['user_id'], unique=False)


def downgrade():
    op.drop_table('partner_moves')
