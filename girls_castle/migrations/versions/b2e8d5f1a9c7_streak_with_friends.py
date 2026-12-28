"""streak with friends

Revision ID: b2e8d5f1a9c7
Revises: a1d7c4e9b2f6
Create Date: 2026-12-28 10:33:26.923612

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b2e8d5f1a9c7'
down_revision = 'a1d7c4e9b2f6'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('streak_duos',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('inviter_id', sa.Integer(), nullable=False),
    sa.Column('friend_id', sa.Integer(), nullable=False),
    sa.Column('days', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=10), server_default='pending', nullable=False),
    sa.Column('starts_on', sa.Date(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['friend_id'], ['users.id'], name='fk_streak_duos_friend', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['inviter_id'], ['users.id'], name='fk_streak_duos_inviter', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('streak_duos', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_streak_duos_friend_id'), ['friend_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_streak_duos_inviter_id'), ['inviter_id'], unique=False)

    op.create_table('streak_notes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('duo_id', sa.Integer(), nullable=False),
    sa.Column('author_id', sa.Integer(), nullable=False),
    sa.Column('to_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('code', sa.String(length=12), nullable=True),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('done_at', sa.DateTime(), nullable=True),
    sa.Column('told', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['author_id'], ['users.id'], name='fk_streak_notes_author', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['duo_id'], ['streak_duos.id'], name='fk_streak_notes_duo', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['to_id'], ['users.id'], name='fk_streak_notes_to', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('duo_id', 'author_id', 'kind', 'day', name='uq_streak_note')
    )
    with op.batch_alter_table('streak_notes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_streak_notes_told'), ['told'], unique=False)

    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('streak_reminders', sa.Boolean(), server_default=sa.true(), nullable=False))



def downgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('streak_reminders')

    with op.batch_alter_table('streak_notes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_streak_notes_told'))

    op.drop_table('streak_notes')
    with op.batch_alter_table('streak_duos', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_streak_duos_inviter_id'))
        batch_op.drop_index(batch_op.f('ix_streak_duos_friend_id'))

    op.drop_table('streak_duos')
