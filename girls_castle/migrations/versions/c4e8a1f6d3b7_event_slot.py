"""events: remember the template slot, and on templates the cancelled dates, so a moved or cancelled event is not created again

Revision ID: c4e8a1f6d3b7
Revises: b6e1d4a9c7f3
Create Date: 2026-12-26 13:30:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'c4e8a1f6d3b7'
down_revision = 'b6e1d4a9c7f3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('slot_at', sa.DateTime(), nullable=True))
    op.execute("UPDATE events SET slot_at = starts_at WHERE template_id IS NOT NULL")
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_constraint('uq_event_template_start', type_='unique')
        batch_op.create_unique_constraint('uq_event_template_slot', ['template_id', 'slot_at'])
    with op.batch_alter_table('event_templates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('skip_dates', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('event_templates', schema=None) as batch_op:
        batch_op.drop_column('skip_dates')
    # Moved events go back to their slot's time: the old rule allows one event per template and start time.
    op.execute("UPDATE events SET starts_at = slot_at WHERE template_id IS NOT NULL AND slot_at IS NOT NULL")
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_constraint('uq_event_template_slot', type_='unique')
        batch_op.create_unique_constraint('uq_event_template_start', ['template_id', 'starts_at'])
        batch_op.drop_column('slot_at')
