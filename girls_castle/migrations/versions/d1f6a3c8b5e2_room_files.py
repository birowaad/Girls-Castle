"""files attached to events and session rooms

Revision ID: d1f6a3c8b5e2
Revises: c8d2f5a1e7b4
Create Date: 2026-12-26 15:20:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'd1f6a3c8b5e2'
down_revision = 'c8d2f5a1e7b4'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'room_files',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('room_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.Column('ext', sa.String(length=8), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('storage', sa.String(length=8), nullable=False),
        sa.Column('key', sa.String(length=80), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['room_id'], ['practice_rooms.id'], name='fk_room_files_room', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_room_files_user', ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_room_files_room_id', 'room_files', ['room_id'])


def downgrade():
    op.drop_index('ix_room_files_room_id', table_name='room_files')
    op.drop_table('room_files')
