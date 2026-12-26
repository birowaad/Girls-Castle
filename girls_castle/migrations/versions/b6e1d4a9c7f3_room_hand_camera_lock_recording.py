"""Practice rooms: raised hand, camera lock, session recording with consent

Revision ID: b6e1d4a9c7f3
Revises: a8d2f6b4c1e9
Create Date: 2026-12-26 13:30:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'b6e1d4a9c7f3'
down_revision = 'a8d2f6b4c1e9'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('hand_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('rec_id', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('rec_yes', sa.String(length=16), nullable=True))
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cams_locked', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade():
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.drop_column('cams_locked')
    with op.batch_alter_table('voice_peers', schema=None) as batch_op:
        batch_op.drop_column('rec_yes')
        batch_op.drop_column('rec_id')
        batch_op.drop_column('hand_at')
