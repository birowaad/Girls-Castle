"""where a member came from, and her request for the next course

Revision ID: c1f8a3e6d2b7
Revises: b2e8d5f1a9c7
Create Date: 2026-12-29 07:30:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'c1f8a3e6d2b7'
down_revision = 'b2e8d5f1a9c7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('signup_source', sa.String(length=24), nullable=True))
        batch_op.add_column(sa.Column('course_interest_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('course_interest_at')
        batch_op.drop_column('signup_source')
