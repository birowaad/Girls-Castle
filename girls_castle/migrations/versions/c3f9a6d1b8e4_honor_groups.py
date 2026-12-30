"""wall of honour by group: a course student's consent to show her points, and the daily claps

Revision ID: c3f9a6d1b8e4
Revises: e8b2d6f4a1c7
Create Date: 2026-12-30 06:30:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'c3f9a6d1b8e4'
down_revision = 'e8b2d6f4a1c7'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('show_points', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table('honor_claps',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('sender_id', sa.Integer(), nullable=False),
    sa.Column('receiver_id', sa.Integer(), nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['receiver_id'], ['users.id'], name='fk_honor_claps_receiver', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sender_id'], ['users.id'], name='fk_honor_claps_sender', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('sender_id', 'receiver_id', 'day', name='uq_honor_clap')
    )
    with op.batch_alter_table('honor_claps', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_honor_claps_receiver_id'), ['receiver_id'], unique=False)


def downgrade():
    op.drop_table('honor_claps')
    with op.batch_alter_table('enrollments', schema=None) as batch_op:
        batch_op.drop_column('show_points')
