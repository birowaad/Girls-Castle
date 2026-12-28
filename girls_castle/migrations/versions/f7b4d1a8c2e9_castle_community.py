"""castle community: posts for all members, announced events

Revision ID: f7b4d1a8c2e9
Revises: e6c3a9d5f1b8
Create Date: 2026-12-28 09:30:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'f7b4d1a8c2e9'
down_revision = 'e6c3a9d5f1b8'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('circle_posts', schema=None) as batch_op:
        batch_op.alter_column('batch_id', existing_type=sa.Integer(), nullable=True)
        batch_op.add_column(sa.Column('is_event', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('event_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('tag_batch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_circle_posts_event_id'), ['event_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_circle_posts_tag_batch_id'), ['tag_batch_id'], unique=False)
        batch_op.create_foreign_key('fk_circle_posts_event', 'events', ['event_id'], ['id'], ondelete='SET NULL')
        batch_op.create_foreign_key('fk_circle_posts_tag', 'batches', ['tag_batch_id'], ['id'], ondelete='SET NULL')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('hall_seen_at', sa.DateTime(), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('hall_seen_at')
    # the community's posts have no batch, so they cannot stay in the older table
    op.execute("DELETE FROM reports WHERE circle_post_id IN (SELECT id FROM circle_posts WHERE batch_id IS NULL)")
    op.execute("DELETE FROM circle_reactions WHERE post_id IN (SELECT id FROM circle_posts WHERE batch_id IS NULL)")
    op.execute("DELETE FROM circle_posts WHERE batch_id IS NULL AND parent_id IS NOT NULL")
    op.execute("DELETE FROM circle_posts WHERE batch_id IS NULL")
    with op.batch_alter_table('circle_posts', schema=None) as batch_op:
        batch_op.drop_constraint('fk_circle_posts_tag', type_='foreignkey')
        batch_op.drop_constraint('fk_circle_posts_event', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_circle_posts_tag_batch_id'))
        batch_op.drop_index(batch_op.f('ix_circle_posts_event_id'))
        batch_op.drop_column('tag_batch_id')
        batch_op.drop_column('event_id')
        batch_op.drop_column('is_event')
        batch_op.alter_column('batch_id', existing_type=sa.Integer(), nullable=False)
