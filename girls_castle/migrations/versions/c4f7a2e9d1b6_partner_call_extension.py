"""Partner call: minutes the partners added to a running call, and who added them

Revision ID: c4f7a2e9d1b6
Revises: b8e4a1d7c3f5
Create Date: 2026-12-27 09:40:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'c4f7a2e9d1b6'
down_revision = 'b8e4a1d7c3f5'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('partner_pairs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('extra_minutes', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('extended_by_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_partner_pairs_extended_by', 'users', ['extended_by_id'], ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('partner_pairs', schema=None) as batch_op:
        batch_op.drop_constraint('fk_partner_pairs_extended_by', type_='foreignkey')
        batch_op.drop_column('extended_by_id')
        batch_op.drop_column('extra_minutes')
