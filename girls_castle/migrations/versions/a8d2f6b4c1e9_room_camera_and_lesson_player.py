"""Practice rooms: optional camera in the call, and a lesson the room watches together

Revision ID: a8d2f6b4c1e9
Revises: f3a7c1d9e5b2
Create Date: 2026-12-22 09:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'a8d2f6b4c1e9'
down_revision = 'f3a7c1d9e5b2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cam', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('view', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('cam_track', sa.String(length=80), nullable=True))
    op.create_table('room_players',
                    sa.Column('room_id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('kind', sa.String(length=8), nullable=True),
                    sa.Column('ref', sa.String(length=500), nullable=True),
                    sa.Column('title', sa.String(length=200), nullable=True),
                    sa.Column('playing', sa.Boolean(), server_default=sa.false(), nullable=False),
                    sa.Column('position', sa.Float(), server_default='0', nullable=False),
                    sa.Column('version', sa.Integer(), server_default='0', nullable=False),
                    sa.Column('updated_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['room_id'], ['practice_rooms.id'], name='fk_room_players_room', ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_room_players_user', ondelete='CASCADE'),
                    sa.PrimaryKeyConstraint('room_id'))


def downgrade():
    op.drop_table('room_players')
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.drop_column('cam_track')
        batch_op.drop_column('view')
        batch_op.drop_column('cam')
