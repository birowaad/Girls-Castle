"""Speaking-coach practice inside challenges: a minute limit per challenge, her coach time and transcript per entry

Revision ID: e4c7a2f9b1d6
Revises: d2f5b8c1e4a7
"""
from alembic import op
import sqlalchemy as sa

revision = "e4c7a2f9b1d6"
down_revision = "d2f5b8c1e4a7"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("challenges") as b:
        b.add_column(sa.Column("coach_minutes", sa.Integer(), nullable=True))
    with op.batch_alter_table("challenge_entries") as b:
        b.add_column(sa.Column("coach_started_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("coach_seconds", sa.Integer(), nullable=True))
        b.add_column(sa.Column("coach_transcript", sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table("challenge_entries") as b:
        b.drop_column("coach_transcript")
        b.drop_column("coach_seconds")
        b.drop_column("coach_started_at")
    with op.batch_alter_table("challenges") as b:
        b.drop_column("coach_minutes")
