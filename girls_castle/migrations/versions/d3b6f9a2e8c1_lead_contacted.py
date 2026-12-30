"""the team wrote to an interested member

Revision ID: d3b6f9a2e8c1
Revises: b7e2d9f4a1c6
Create Date: 2026-12-29 14:30:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'd3b6f9a2e8c1'
down_revision = 'b7e2d9f4a1c6'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('lead_contacted_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('lead_contacted_at')
