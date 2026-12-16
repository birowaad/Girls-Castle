"""events redesign: event type, featured, weekly repeats, saved events, daily templates

Revision ID: b7e3f1a9c2d4
Revises: d4a7c1e5b9f2
Create Date: 2026-12-16 12:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b7e3f1a9c2d4'
down_revision = 'd4a7c1e5b9f2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('event_templates',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=160), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('event_type', sa.String(length=20), nullable=False),
    sa.Column('category', sa.String(length=40), nullable=True),
    sa.Column('level', sa.String(length=8), nullable=True),
    sa.Column('local_time', sa.String(length=5), nullable=False),
    sa.Column('weekdays', sa.String(length=20), nullable=False),
    sa.Column('duration_minutes', sa.Integer(), nullable=False),
    sa.Column('capacity', sa.Integer(), nullable=False),
    sa.Column('host_id', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['host_id'], ['users.id'], name='fk_event_templates_host'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('event_type', sa.String(length=20), server_default='speaking', nullable=False))
        batch_op.add_column(sa.Column('is_featured', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('series_id', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('repeat_days', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('repeat_until', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('template_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_events_series_id'), ['series_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_events_template_id'), ['template_id'], unique=False)
        batch_op.create_unique_constraint('uq_event_template_start', ['template_id', 'starts_at'])
        batch_op.create_foreign_key('fk_events_template', 'event_templates', ['template_id'], ['id'], ondelete='SET NULL')
    # Official events were the "featured" ones before; keep them on the Featured tab.
    op.execute("UPDATE events SET is_featured = true WHERE kind = 'official'")
    op.execute("UPDATE events SET event_type = 'club' WHERE kind = 'official'")
    op.create_table('event_saves',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['event_id'], ['events.id'], name='fk_event_saves_event', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_event_saves_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('event_id', 'user_id', name='uq_event_save')
    )
    with op.batch_alter_table('event_saves', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_event_saves_event_id'), ['event_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_event_saves_user_id'), ['user_id'], unique=False)


def downgrade():
    with op.batch_alter_table('event_saves', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_event_saves_user_id'))
        batch_op.drop_index(batch_op.f('ix_event_saves_event_id'))
    op.drop_table('event_saves')
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_constraint('fk_events_template', type_='foreignkey')
        batch_op.drop_constraint('uq_event_template_start', type_='unique')
        batch_op.drop_index(batch_op.f('ix_events_template_id'))
        batch_op.drop_index(batch_op.f('ix_events_series_id'))
        batch_op.drop_column('template_id')
        batch_op.drop_column('repeat_until')
        batch_op.drop_column('repeat_days')
        batch_op.drop_column('series_id')
        batch_op.drop_column('is_featured')
        batch_op.drop_column('event_type')
    op.drop_table('event_templates')
