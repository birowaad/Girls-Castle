"""trainer reactions and course circles

Revision ID: e6c3a9d5f1b8
Revises: c9e5a2d7f1b4
Create Date: 2026-12-28 07:56:35.935801

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'e6c3a9d5f1b8'
down_revision = 'c9e5a2d7f1b4'
branch_labels = None
depends_on = None

def upgrade():

    op.create_table('circle_posts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=False),
    sa.Column('author_id', sa.Integer(), nullable=False),
    sa.Column('parent_id', sa.Integer(), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('is_pinned', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('is_hidden', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('nonce', sa.String(length=32), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['author_id'], ['users.id'], name='fk_circle_posts_author', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], name='fk_circle_posts_batch', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['parent_id'], ['circle_posts.id'], name='fk_circle_posts_parent', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('nonce')
    )
    with op.batch_alter_table('circle_posts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_circle_posts_author_id'), ['author_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_circle_posts_batch_id'), ['batch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_circle_posts_parent_id'), ['parent_id'], unique=False)

    op.create_table('circle_seen',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('batch_id', sa.Integer(), nullable=False),
    sa.Column('seen_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['batch_id'], ['batches.id'], name='fk_circle_seen_batch', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_circle_seen_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', 'batch_id')
    )
    op.create_table('circle_reactions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('post_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['circle_posts.id'], name='fk_circle_reactions_post', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_circle_reactions_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('post_id', 'user_id', name='uq_circle_reaction')
    )
    with op.batch_alter_table('circle_reactions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_circle_reactions_user_id'), ['user_id'], unique=False)

    op.create_table('task_cheers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('author_id', sa.Integer(), nullable=False),
    sa.Column('progress_id', sa.Integer(), nullable=True),
    sa.Column('entry_id', sa.Integer(), nullable=True),
    sa.Column('kind', sa.String(length=10), nullable=True),
    sa.Column('note', sa.String(length=300), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['author_id'], ['users.id'], name='fk_task_cheers_author', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['entry_id'], ['challenge_entries.id'], name='fk_task_cheers_entry', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['progress_id'], ['lesson_progress.id'], name='fk_task_cheers_progress', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_task_cheers_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('author_id', 'entry_id', name='uq_task_cheer_entry'),
    sa.UniqueConstraint('author_id', 'progress_id', name='uq_task_cheer_progress')
    )
    with op.batch_alter_table('task_cheers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_task_cheers_entry_id'), ['entry_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_task_cheers_progress_id'), ['progress_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_task_cheers_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('circle_post_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_reports_circle_post', 'circle_posts', ['circle_post_id'], ['id'], ondelete='CASCADE')

def downgrade():

    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_constraint('fk_reports_circle_post', type_='foreignkey')
        batch_op.drop_column('circle_post_id')

    with op.batch_alter_table('task_cheers', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_task_cheers_user_id'))
        batch_op.drop_index(batch_op.f('ix_task_cheers_progress_id'))
        batch_op.drop_index(batch_op.f('ix_task_cheers_entry_id'))

    op.drop_table('task_cheers')
    with op.batch_alter_table('circle_reactions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_circle_reactions_user_id'))

    op.drop_table('circle_reactions')
    op.drop_table('circle_seen')
    with op.batch_alter_table('circle_posts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_circle_posts_parent_id'))
        batch_op.drop_index(batch_op.f('ix_circle_posts_batch_id'))
        batch_op.drop_index(batch_op.f('ix_circle_posts_author_id'))

    op.drop_table('circle_posts')

