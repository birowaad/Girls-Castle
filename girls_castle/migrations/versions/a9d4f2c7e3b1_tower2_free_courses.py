"""Tower 2 free courses, course practice sessions, light screen sharing

Revision ID: a9d4f2c7e3b1
Revises: a9d3f6c2e8b4
Create Date: 2026-12-20 06:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'a9d4f2c7e3b1'
down_revision = 'a9d3f6c2e8b4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('programs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tower', sa.Integer(), server_default='1', nullable=False))
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('program_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('lesson_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_events_program_id'), ['program_id'], unique=False)
        batch_op.create_foreign_key('fk_events_program', 'programs', ['program_id'], ['id'], ondelete='SET NULL')
        batch_op.create_foreign_key('fk_events_lesson', 'lessons', ['lesson_id'], ['id'], ondelete='SET NULL')
    with op.batch_alter_table('event_templates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('program_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_event_templates_program_id'), ['program_id'], unique=False)
        batch_op.create_foreign_key('fk_event_templates_program', 'programs', ['program_id'], ['id'], ondelete='CASCADE')
    op.create_table('room_screens',
                    sa.Column('room_id', sa.Integer(), nullable=False),
                    sa.Column('sharer_id', sa.Integer(), nullable=False),
                    sa.Column('frame', sa.LargeBinary(), nullable=True),
                    sa.Column('version', sa.Integer(), server_default='0', nullable=False),
                    sa.Column('updated_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['room_id'], ['practice_rooms.id'], name='fk_room_screens_room', ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['sharer_id'], ['users.id'], name='fk_room_screens_sharer', ondelete='CASCADE'),
                    sa.PrimaryKeyConstraint('room_id'))


def downgrade():
    op.drop_table('room_screens')
    with op.batch_alter_table('event_templates', schema=None) as batch_op:
        batch_op.drop_constraint('fk_event_templates_program', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_event_templates_program_id'))
        batch_op.drop_column('program_id')
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_constraint('fk_events_lesson', type_='foreignkey')
        batch_op.drop_constraint('fk_events_program', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_events_program_id'))
        batch_op.drop_column('lesson_id')
        batch_op.drop_column('program_id')
    with op.batch_alter_table('programs', schema=None) as batch_op:
        batch_op.drop_column('tower')
