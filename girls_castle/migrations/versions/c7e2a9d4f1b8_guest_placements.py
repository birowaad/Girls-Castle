"""placement test without an account

Revision ID: c7e2a9d4f1b8
Revises: b2e8d5f1a9c7
Create Date: 2026-12-29 08:00:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c7e2a9d4f1b8'
down_revision = 'b2e8d5f1a9c7'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('guest_placements',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('token', sa.String(length=32), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=True),
    sa.Column('speaking_score', sa.Integer(), nullable=False),
    sa.Column('total', sa.Integer(), nullable=False),
    sa.Column('suggested_level', sa.String(length=8), nullable=False),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('claimed_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token')
    )
    op.create_index('ix_guest_placements_created_at', 'guest_placements', ['created_at'])
    op.create_table('guest_placement_audio',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('guest_id', sa.Integer(), nullable=False),
    sa.Column('n', sa.Integer(), nullable=False),
    sa.Column('mime', sa.String(length=40), nullable=False),
    sa.Column('data', sa.LargeBinary(), nullable=False),
    sa.ForeignKeyConstraint(['guest_id'], ['guest_placements.id'], name='fk_guest_placement_audio', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('guest_id', 'n', name='uq_guest_placement_audio')
    )
    op.create_index('ix_guest_placement_audio_guest_id', 'guest_placement_audio', ['guest_id'])


def downgrade():
    op.drop_table('guest_placement_audio')
    op.drop_table('guest_placements')
