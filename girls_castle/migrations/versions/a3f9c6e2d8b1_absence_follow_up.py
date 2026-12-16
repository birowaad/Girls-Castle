"""absence follow-up: last_seen_at and absence_nudges

Revision ID: a3f9c6e2d8b1
Revises: e9f1a3c5b7d2
Create Date: 2026-12-16 22:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'a3f9c6e2d8b1'
down_revision = 'e9f1a3c5b7d2'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('last_seen_at', sa.DateTime(), nullable=True))
        batch_op.create_index(batch_op.f('ix_users_last_seen_at'), ['last_seen_at'], unique=False)
    # start everyone "seen now": nobody gets an absence message for a gap from before this feature existed
    op.execute(sa.text("UPDATE users SET last_seen_at = CURRENT_TIMESTAMP"))
    op.create_table('absence_nudges',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('anchor', sa.Date(), nullable=False),
    sa.Column('step', sa.Integer(), nullable=False),
    sa.Column('telegram_ok', sa.Boolean(), nullable=False),
    sa.Column('sent_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_absence_nudges_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'anchor', 'step', name='uq_absence_nudge')
    )
    with op.batch_alter_table('absence_nudges', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_absence_nudges_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_absence_nudges_sent_at'), ['sent_at'], unique=False)


def downgrade():
    with op.batch_alter_table('absence_nudges', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_absence_nudges_sent_at'))
        batch_op.drop_index(batch_op.f('ix_absence_nudges_user_id'))
    op.drop_table('absence_nudges')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_last_seen_at'))
        batch_op.drop_column('last_seen_at')
