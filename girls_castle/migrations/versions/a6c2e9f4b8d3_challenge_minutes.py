"""challenges: practice minutes a finished challenge adds to a member's hours

Revision ID: a6c2e9f4b8d3
Revises: f3b8e2c6a9d1
Create Date: 2026-12-19 15:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'a6c2e9f4b8d3'
down_revision = 'f3b8e2c6a9d1'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('challenges', schema=None) as batch_op:
        batch_op.add_column(sa.Column('minutes', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('challenges', schema=None) as batch_op:
        batch_op.drop_column('minutes')
