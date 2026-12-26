"""daily task messages on Telegram, help requests, member time zone

Revision ID: e7b1c4d8a2f9
Revises: a4d9e2b7c6f1
Create Date: 2026-12-26 16:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'e7b1c4d8a2f9'
down_revision = 'a4d9e2b7c6f1'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('task_reminders', sa.Boolean(), server_default=sa.true(), nullable=False))
        batch_op.add_column(sa.Column('tz_offset', sa.Integer(), nullable=True))
    op.create_table('task_nudges',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('day', sa.Date(), nullable=False),
                    sa.Column('kind', sa.String(length=10), nullable=False),
                    sa.Column('key', sa.String(length=32), nullable=False),
                    sa.Column('telegram_ok', sa.Boolean(), server_default=sa.false(), nullable=False),
                    sa.Column('sent_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_task_nudges_user', ondelete='CASCADE'),
                    sa.PrimaryKeyConstraint('id'),
                    sa.UniqueConstraint('user_id', 'kind', 'key', name='uq_task_nudge'))
    op.create_index('ix_task_nudges_user_id', 'task_nudges', ['user_id'])
    op.create_index('ix_task_nudges_day', 'task_nudges', ['day'])
    op.create_table('task_help_requests',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('batch_id', sa.Integer(), nullable=False),
                    sa.Column('reason', sa.String(length=10), nullable=False),
                    sa.Column('waiting', sa.Integer(), server_default='0', nullable=False),
                    sa.Column('status', sa.String(length=10), server_default='open', nullable=False),
                    sa.Column('handled_by_id', sa.Integer(), nullable=True),
                    sa.Column('created_at', sa.DateTime(), nullable=False),
                    sa.Column('done_at', sa.DateTime(), nullable=True),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_task_help_user', ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], name='fk_task_help_batch', ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['handled_by_id'], ['users.id'], name='fk_task_help_handled_by',
                                            ondelete='SET NULL'),
                    sa.PrimaryKeyConstraint('id'))
    for col in ('user_id', 'batch_id', 'status'):
        op.create_index(f'ix_task_help_requests_{col}', 'task_help_requests', [col])


def downgrade():
    op.drop_table('task_help_requests')
    op.drop_table('task_nudges')
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('tz_offset')
        batch_op.drop_column('task_reminders')
