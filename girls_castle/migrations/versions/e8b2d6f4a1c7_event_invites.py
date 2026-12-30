"""invite companions to an event

Revision ID: e8b2d6f4a1c7
Revises: d3b6f9a2e8c1
Create Date: 2026-12-30 03:10:00

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e8b2d6f4a1c7'
down_revision = 'd3b6f9a2e8c1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('event_invites',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('inviter_id', sa.Integer(), nullable=False),
    sa.Column('invitee_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=10), server_default='pending', nullable=False),
    sa.Column('told', sa.String(length=10), nullable=True),
    sa.Column('told_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['event_id'], ['events.id'], name='fk_event_invites_event', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['invitee_id'], ['users.id'], name='fk_event_invites_invitee', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['inviter_id'], ['users.id'], name='fk_event_invites_inviter', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('event_id', 'inviter_id', 'invitee_id', name='uq_event_invite')
    )
    with op.batch_alter_table('event_invites', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_event_invites_invitee_id'), ['invitee_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_event_invites_inviter_id'), ['inviter_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_event_invites_told_at'), ['told_at'], unique=False)


def downgrade():
    op.drop_table('event_invites')
