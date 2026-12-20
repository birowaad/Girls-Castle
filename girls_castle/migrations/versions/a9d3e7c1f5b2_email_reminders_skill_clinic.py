"""absence emails + Tower 1 grammar / pronunciation clinic

Revision ID: a9d3e7c1f5b2
Revises: f6a2c8e4b1d3
Create Date: 2026-12-20 06:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'a9d3e7c1f5b2'
down_revision = 'f6a2c8e4b1d3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_reminders', sa.Boolean(), server_default=sa.true(), nullable=False))
    with op.batch_alter_table('absence_nudges', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_ok', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=24), server_default='lesson', nullable=False))
    op.create_table('skill_requests',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('batch_id', sa.Integer(), nullable=True),
                    sa.Column('skill', sa.String(length=16), nullable=False),
                    sa.Column('body', sa.Text(), nullable=False),
                    sa.Column('status', sa.String(length=10), server_default='open', nullable=False),
                    sa.Column('session_id', sa.Integer(), nullable=True),
                    sa.Column('trainer_note', sa.Text(), nullable=True),
                    sa.Column('handled_by_id', sa.Integer(), nullable=True),
                    sa.Column('created_at', sa.DateTime(), nullable=False),
                    sa.Column('done_at', sa.DateTime(), nullable=True),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_skill_requests_user', ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], name='fk_skill_requests_batch', ondelete='SET NULL'),
                    sa.ForeignKeyConstraint(['session_id'], ['sessions.id'], name='fk_skill_requests_session', ondelete='SET NULL'),
                    sa.ForeignKeyConstraint(['handled_by_id'], ['users.id'], name='fk_skill_requests_handled_by'),
                    sa.PrimaryKeyConstraint('id'))
    with op.batch_alter_table('skill_requests', schema=None) as batch_op:
        for col in ('user_id', 'batch_id', 'status', 'session_id', 'created_at'):
            batch_op.create_index(batch_op.f(f'ix_skill_requests_{col}'), [col], unique=False)


def downgrade():
    with op.batch_alter_table('skill_requests', schema=None) as batch_op:
        for col in ('user_id', 'batch_id', 'status', 'session_id', 'created_at'):
            batch_op.drop_index(batch_op.f(f'ix_skill_requests_{col}'))
    op.drop_table('skill_requests')
    with op.batch_alter_table('sessions', schema=None) as batch_op:
        batch_op.drop_column('kind')
    with op.batch_alter_table('absence_nudges', schema=None) as batch_op:
        batch_op.drop_column('email_ok')
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('email_reminders')
