"""course groups and castle community: pictures, voice notes, polls, mentions

Revision ID: b7e2d9f4a1c6
Revises: a9d4c7e1f6b3
Create Date: 2026-12-29 12:37:03.912109

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7e2d9f4a1c6'
down_revision = 'a9d4c7e1f6b3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('circle_mentions',
    sa.Column('post_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['circle_posts.id'], name='fk_circle_mentions_post', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_circle_mentions_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('post_id', 'user_id')
    )
    with op.batch_alter_table('circle_mentions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_circle_mentions_user_id'), ['user_id'], unique=False)

    op.create_table('circle_poll_options',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('post_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('text', sa.String(length=80), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['circle_posts.id'], name='fk_circle_poll_options_post', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('circle_poll_options', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_circle_poll_options_post_id'), ['post_id'], unique=False)

    op.create_table('circle_votes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('post_id', sa.Integer(), nullable=False),
    sa.Column('option_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['option_id'], ['circle_poll_options.id'], name='fk_circle_votes_option', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['post_id'], ['circle_posts.id'], name='fk_circle_votes_post', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_circle_votes_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('post_id', 'user_id', name='uq_circle_vote')
    )
    with op.batch_alter_table('circle_votes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_circle_votes_option_id'), ['option_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_circle_votes_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('circle_posts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('image_key', sa.String(length=60), nullable=True))
        batch_op.add_column(sa.Column('image_store', sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column('image_w', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('image_h', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('audio_key', sa.String(length=60), nullable=True))
        batch_op.add_column(sa.Column('audio_store', sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column('audio_seconds', sa.Integer(), nullable=True))



def downgrade():
    with op.batch_alter_table('circle_posts', schema=None) as batch_op:
        batch_op.drop_column('audio_seconds')
        batch_op.drop_column('audio_store')
        batch_op.drop_column('audio_key')
        batch_op.drop_column('image_h')
        batch_op.drop_column('image_w')
        batch_op.drop_column('image_store')
        batch_op.drop_column('image_key')

    with op.batch_alter_table('circle_votes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_circle_votes_user_id'))
        batch_op.drop_index(batch_op.f('ix_circle_votes_option_id'))

    op.drop_table('circle_votes')
    with op.batch_alter_table('circle_poll_options', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_circle_poll_options_post_id'))

    op.drop_table('circle_poll_options')
    with op.batch_alter_table('circle_mentions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_circle_mentions_user_id'))

    op.drop_table('circle_mentions')
