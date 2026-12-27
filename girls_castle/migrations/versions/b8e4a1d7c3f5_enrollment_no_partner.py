"""Partner call: a seat can be left out of the daily pairs (teachers in the batch)

Revision ID: b8e4a1d7c3f5
Revises: a6d3f9b1c8e2
Create Date: 2026-12-27 07:40:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'b8e4a1d7c3f5'
down_revision = 'a6d3f9b1c8e2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('no_partner', sa.Boolean(), nullable=True))


def downgrade():
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.drop_column('no_partner')
