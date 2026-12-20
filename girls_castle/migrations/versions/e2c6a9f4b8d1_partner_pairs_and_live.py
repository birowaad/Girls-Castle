"""Daily partner pairs and live sessions in the course weekly plan

Revision ID: e2c6a9f4b8d1
Revises: d8b3f1e6a2c4
Create Date: 2026-12-20 20:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'e2c6a9f4b8d1'
down_revision = 'd8b3f1e6a2c4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=8), nullable=True))
        batch_op.add_column(sa.Column('batch_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_practice_rooms_batch', 'batches', ['batch_id'], ['id'], ondelete='SET NULL')
    with op.batch_alter_table('lessons', schema=None) as batch_op:
        batch_op.add_column(sa.Column('session_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_lessons_session', 'sessions', ['session_id'], ['id'], ondelete='SET NULL')
    op.create_table(
        'partner_pairs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('lesson_id', sa.Integer(), nullable=False),
        sa.Column('batch_id', sa.Integer(), nullable=False),
        sa.Column('user_ids', sa.String(length=40), nullable=False),
        sa.Column('room_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['lesson_id'], ['lessons.id'], name='fk_partner_pairs_lesson', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], name='fk_partner_pairs_batch', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['room_id'], ['practice_rooms.id'], name='fk_partner_pairs_room', ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('partner_pairs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_partner_pairs_lesson_id'), ['lesson_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_partner_pairs_batch_id'), ['batch_id'], unique=False)


def downgrade():
    with op.batch_alter_table('partner_pairs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_partner_pairs_batch_id'))
        batch_op.drop_index(batch_op.f('ix_partner_pairs_lesson_id'))
    op.drop_table('partner_pairs')
    with op.batch_alter_table('lessons', schema=None) as batch_op:
        batch_op.drop_constraint('fk_lessons_session', type_='foreignkey')
        batch_op.drop_column('session_id')
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.drop_constraint('fk_practice_rooms_batch', type_='foreignkey')
        batch_op.drop_column('batch_id')
        batch_op.drop_column('kind')
