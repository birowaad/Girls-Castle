"""Tower 1 course engine: tasks graded by the trainer, coach goal minutes then free continuation, challenge image

Revision ID: a9d3f6c2e8b4
Revises: a9d3e7c1f5b2
"""
from alembic import op
import sqlalchemy as sa

revision = "a9d3f6c2e8b4"
down_revision = "a9d3e7c1f5b2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("lessons") as b:
        b.add_column(sa.Column("review_mode", sa.String(length=10), nullable=True))
    with op.batch_alter_table("lesson_progress") as b:
        b.add_column(sa.Column("teacher_score", sa.Integer(), nullable=True))
        b.add_column(sa.Column("teacher_feedback", sa.Text(), nullable=True))
        b.add_column(sa.Column("graded_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("graded_by_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_lesson_progress_grader", "users", ["graded_by_id"], ["id"], ondelete="SET NULL")
    with op.batch_alter_table("challenges") as b:
        b.add_column(sa.Column("image_key", sa.String(length=120), nullable=True))
    with op.batch_alter_table("challenge_entries") as b:
        b.add_column(sa.Column("coach_closed_at", sa.DateTime(), nullable=True))
    # coach sessions that already ended under the old rule (time up = end) stay ended
    op.execute("UPDATE challenge_entries SET coach_closed_at = COALESCE(done_at, coach_started_at) "
               "WHERE coach_seconds IS NOT NULL")


def downgrade():
    with op.batch_alter_table("challenge_entries") as b:
        b.drop_column("coach_closed_at")
    with op.batch_alter_table("challenges") as b:
        b.drop_column("image_key")
    with op.batch_alter_table("lesson_progress") as b:
        b.drop_constraint("fk_lesson_progress_grader", type_="foreignkey")
        b.drop_column("graded_by_id")
        b.drop_column("graded_at")
        b.drop_column("teacher_feedback")
        b.drop_column("teacher_score")
    with op.batch_alter_table("lessons") as b:
        b.drop_column("review_mode")
