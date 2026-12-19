"""challenges: optional paid programme (Tower 1 challenge for confirmed seats only) and when it was announced

Revision ID: c8e3a5d7f1b9
Revises: b7d1f4a9c2e5
Create Date: 2026-12-19 16:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'c8e3a5d7f1b9'
down_revision = 'b7d1f4a9c2e5'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('challenges', schema=None) as batch_op:
        batch_op.add_column(sa.Column('program_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('announced_at', sa.DateTime(), nullable=True))
        batch_op.create_index(batch_op.f('ix_challenges_program_id'), ['program_id'], unique=False)
        batch_op.create_foreign_key('fk_challenges_program', 'programs', ['program_id'], ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('challenges', schema=None) as batch_op:
        batch_op.drop_constraint('fk_challenges_program', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_challenges_program_id'))
        batch_op.drop_column('announced_at')
        batch_op.drop_column('program_id')
