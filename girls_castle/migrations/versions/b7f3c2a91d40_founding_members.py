"""founding members: share link, visits, 6 months of full access

Revision ID: b7f3c2a91d40
Revises: d6e1f6597e80
Create Date: 2026-12-15 21:40:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b7f3c2a91d40'
down_revision = 'd6e1f6597e80'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('ref_code', sa.String(length=12), nullable=True))
        batch_op.add_column(sa.Column('founding_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('founding_until', sa.DateTime(), nullable=True))
        batch_op.create_index(batch_op.f('ix_users_ref_code'), ['ref_code'], unique=True)

    op.create_table('referral_visits',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('referrer_id', sa.Integer(), nullable=False),
    sa.Column('visitor_hash', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['referrer_id'], ['users.id'], name='fk_referral_visits_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('referrer_id', 'visitor_hash', name='uq_referral_visit')
    )
    with op.batch_alter_table('referral_visits', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_referral_visits_referrer_id'), ['referrer_id'], unique=False)


def downgrade():
    with op.batch_alter_table('referral_visits', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_referral_visits_referrer_id'))
    op.drop_table('referral_visits')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_ref_code'))
        batch_op.drop_column('founding_until')
        batch_op.drop_column('founding_at')
        batch_op.drop_column('ref_code')
