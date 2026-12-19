"""castle points: spends (placement retake) and admin-editable site settings

Revision ID: b7d1f4a9c2e5
Revises: a6c2e9f4b8d3
Create Date: 2026-12-19 16:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b7d1f4a9c2e5'
down_revision = 'a6c2e9f4b8d3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('site_settings',
                    sa.Column('key', sa.String(length=60), nullable=False),
                    sa.Column('value', sa.String(length=200), nullable=False),
                    sa.Column('updated_at', sa.DateTime(), nullable=False),
                    sa.PrimaryKeyConstraint('key'))
    op.create_table('point_spends',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('points', sa.Integer(), nullable=False),
                    sa.Column('reason', sa.String(length=30), nullable=False),
                    sa.Column('created_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id']),
                    sa.PrimaryKeyConstraint('id'))
    with op.batch_alter_table('point_spends', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_point_spends_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_point_spends_created_at'), ['created_at'], unique=False)


def downgrade():
    with op.batch_alter_table('point_spends', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_point_spends_created_at'))
        batch_op.drop_index(batch_op.f('ix_point_spends_user_id'))
    op.drop_table('point_spends')
    op.drop_table('site_settings')
