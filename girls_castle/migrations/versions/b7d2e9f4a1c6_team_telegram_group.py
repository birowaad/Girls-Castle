"""team Telegram group and its topics

Revision ID: b7d2e9f4a1c6
Revises: d4a7c1e5b9f2
Create Date: 2026-12-16 10:30:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b7d2e9f4a1c6'
down_revision = 'd4a7c1e5b9f2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'team_groups',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('chat_id', sa.String(length=32), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=True),
        sa.Column('is_forum', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('selected', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('notify', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('last_seen', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('chat_id'),
    )
    op.create_table(
        'team_topics',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('chat_id', sa.String(length=32), nullable=False),
        sa.Column('key', sa.String(length=30), nullable=False),
        sa.Column('thread_id', sa.Integer(), nullable=True),
        sa.Column('message_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('chat_id', 'key', name='uq_team_topic'),
    )
    with op.batch_alter_table('team_topics', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_team_topics_chat_id'), ['chat_id'], unique=False)


def downgrade():
    with op.batch_alter_table('team_topics', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_team_topics_chat_id'))
    op.drop_table('team_topics')
    op.drop_table('team_groups')
