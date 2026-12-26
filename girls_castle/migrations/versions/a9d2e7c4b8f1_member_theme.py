"""member's day / night choice

Revision ID: a9d2e7c4b8f1
Revises: b5e8d1c3f7a6
"""
import sqlalchemy as sa
from alembic import op

revision = "a9d2e7c4b8f1"
down_revision = "b5e8d1c3f7a6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("member_profiles") as batch:
        batch.add_column(sa.Column("theme", sa.String(length=5), nullable=True))


def downgrade():
    with op.batch_alter_table("member_profiles") as batch:
        batch.drop_column("theme")
