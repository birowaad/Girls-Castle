"""Which survey a row is: the end-of-course one, or the short one about the platform opened during the course

Revision ID: c8d3b5f7a2e6
Revises: b6e1f4a9c3d7
"""
from alembic import op
import sqlalchemy as sa

revision = 'c8d3b5f7a2e6'
down_revision = 'b6e1f4a9c3d7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('course_feedback') as batch_op:
        batch_op.add_column(sa.Column('form', sa.String(length=10), nullable=False, server_default='end'))


def downgrade():
    op.execute("DELETE FROM course_feedback_answers WHERE feedback_id IN (SELECT id FROM course_feedback WHERE form <> 'end')")
    op.execute("DELETE FROM course_feedback WHERE form <> 'end'")
    with op.batch_alter_table('course_feedback') as batch_op:
        batch_op.drop_column('form')
