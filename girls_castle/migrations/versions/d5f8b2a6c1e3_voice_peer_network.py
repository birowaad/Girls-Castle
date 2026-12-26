"""Practice rooms: how good each member's connection is

Revision ID: d5f8b2a6c1e3
Revises: c3e7a1f5d9b4
Create Date: 2026-12-26 19:10:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'd5f8b2a6c1e3'
down_revision = 'c3e7a1f5d9b4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('net', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.drop_column('net')
