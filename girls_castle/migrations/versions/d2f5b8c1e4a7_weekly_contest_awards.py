"""weekly contest: 20% discount awards for Tower 1 and Tower 2 winners

Revision ID: d2f5b8c1e4a7
Revises: c8e3a5d7f1b9
Create Date: 2026-12-19 19:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'd2f5b8c1e4a7'
down_revision = 'c8e3a5d7f1b9'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('contest_awards',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('tower', sa.Integer(), nullable=False),
                    sa.Column('batch_id', sa.Integer(), nullable=True),
                    sa.Column('week_start', sa.Date(), nullable=False),
                    sa.Column('percent', sa.Integer(), nullable=False),
                    sa.Column('code', sa.String(length=16), nullable=False),
                    sa.Column('status', sa.String(length=10), nullable=False),
                    sa.Column('enrollment_id', sa.Integer(), nullable=True),
                    sa.Column('used_at', sa.DateTime(), nullable=True),
                    sa.Column('awarded_by_id', sa.Integer(), nullable=True),
                    sa.Column('created_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_contest_awards_user', ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], name='fk_contest_awards_batch', ondelete='SET NULL'),
                    sa.ForeignKeyConstraint(['enrollment_id'], ['enrollments.id'], name='fk_contest_awards_enrollment',
                                            ondelete='SET NULL'),
                    sa.ForeignKeyConstraint(['awarded_by_id'], ['users.id'], name='fk_contest_awards_by', ondelete='SET NULL'),
                    sa.PrimaryKeyConstraint('id'),
                    sa.UniqueConstraint('code'))
    with op.batch_alter_table('contest_awards', schema=None) as batch_op:
        for col in ('user_id', 'batch_id', 'week_start', 'status', 'enrollment_id'):
            batch_op.create_index(batch_op.f(f'ix_contest_awards_{col}'), [col], unique=False)


def downgrade():
    with op.batch_alter_table('contest_awards', schema=None) as batch_op:
        for col in ('user_id', 'batch_id', 'week_start', 'status', 'enrollment_id'):
            batch_op.drop_index(batch_op.f(f'ix_contest_awards_{col}'))
    op.drop_table('contest_awards')
