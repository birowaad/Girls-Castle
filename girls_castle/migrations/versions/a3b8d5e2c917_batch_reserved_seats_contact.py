"""batch seats reserved outside the platform; program trainer contact link

Revision ID: a3b8d5e2c917
Revises: f2a7c9d4e1b6
Create Date: 2026-12-16 08:40:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'a3b8d5e2c917'
down_revision = 'f2a7c9d4e1b6'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('batches', schema=None) as batch_op:
        batch_op.add_column(sa.Column('reserved_seats', sa.Integer(), server_default='0', nullable=False))
    with op.batch_alter_table('programs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('contact_url', sa.String(length=500), nullable=True))


def downgrade():
    with op.batch_alter_table('programs', schema=None) as batch_op:
        batch_op.drop_column('contact_url')
    with op.batch_alter_table('batches', schema=None) as batch_op:
        batch_op.drop_column('reserved_seats')
