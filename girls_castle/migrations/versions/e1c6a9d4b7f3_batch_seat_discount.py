"""seat price and discount per batch; 20% off the next course (Batch 6)

Revision ID: e1c6a9d4b7f3
Revises: d7b2f5a8c3e1
Create Date: 2026-12-27 13:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'e1c6a9d4b7f3'
down_revision = 'd7b2f5a8c3e1'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('batches', schema=None) as batch_op:
        batch_op.add_column(sa.Column('price', sa.Numeric(precision=8, scale=2), nullable=True))
        batch_op.add_column(sa.Column('discount_percent', sa.Integer(), server_default='0', nullable=False))
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('discount_percent', sa.Integer(), server_default='0', nullable=False))

    # Abeer, 2026-12-27: 20% off a seat in the next course. On the live site that is Batch 6, the only batch taking
    # registrations. From here on the offer is changed or ended in the batch form.
    next_course = ("SELECT b.id FROM batches b JOIN programs p ON p.id = b.program_id "
                   "WHERE p.tower = 1 AND b.status IN ('open', 'upcoming') AND TRIM(b.name) = 'Batch 6'")
    op.execute(f"UPDATE enrollments SET discount_percent = 20 WHERE status = 'pending' AND batch_id IN ({next_course})")
    op.execute(f"UPDATE batches SET discount_percent = 20 WHERE id IN (SELECT id FROM ({next_course}) AS n)")


def downgrade():
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.drop_column('discount_percent')
    with op.batch_alter_table('batches', schema=None) as batch_op:
        batch_op.drop_column('discount_percent')
        batch_op.drop_column('price')
