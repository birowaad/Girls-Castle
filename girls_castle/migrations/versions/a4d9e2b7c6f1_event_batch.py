"""events and daily templates can be linked to a batch: its students are reminded without booking

Revision ID: a4d9e2b7c6f1
Revises: c8d2f5a1e7b4
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa


revision = 'a4d9e2b7c6f1'
down_revision = 'c8d2f5a1e7b4'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('events', 'event_templates'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('batch_id', sa.Integer(), nullable=True))
            batch_op.create_index(batch_op.f(f'ix_{table}_batch_id'), ['batch_id'], unique=False)
            batch_op.create_foreign_key(f'fk_{table}_batch', 'batches', ['batch_id'], ['id'], ondelete='SET NULL')


def downgrade():
    for table in ('event_templates', 'events'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(f'fk_{table}_batch', type_='foreignkey')
            batch_op.drop_index(batch_op.f(f'ix_{table}_batch_id'))
            batch_op.drop_column('batch_id')
