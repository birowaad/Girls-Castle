"""question wheel: topics, questions, schedule, spins in rooms; members per small room on events

Revision ID: e8b5c2f7a9d4
Revises: d3b6f9a2e8c1
Create Date: 2026-12-30 03:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'e8b5c2f7a9d4'
down_revision = 'd3b6f9a2e8c1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'question_topics',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('slug', sa.String(40), unique=True),
        sa.Column('name_ar', sa.String(120), nullable=False),
        sa.Column('name_en', sa.String(120), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False))
    op.create_table(
        'wheel_questions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('topic_id', sa.Integer(), sa.ForeignKey('question_topics.id', name='fk_wheel_questions_topic', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(12), nullable=False),
        sa.Column('level', sa.String(8), nullable=False),
        sa.Column('text_en', sa.String(300), nullable=False),
        sa.Column('text_ar', sa.String(300), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False))
    op.create_index('ix_wheel_questions_topic_id', 'wheel_questions', ['topic_id'])
    op.create_table(
        'topic_slots',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('starts_on', sa.Date(), nullable=False, unique=True),
        sa.Column('topic_id', sa.Integer(), sa.ForeignKey('question_topics.id', name='fk_topic_slots_topic', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False))
    op.create_table(
        'room_spins',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('room_id', sa.Integer(), sa.ForeignKey('practice_rooms.id', name='fk_room_spins_room', ondelete='CASCADE'), nullable=False),
        sa.Column('question_id', sa.Integer(), sa.ForeignKey('wheel_questions.id', name='fk_room_spins_question', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', name='fk_room_spins_user', ondelete='CASCADE')),
        sa.Column('swapped', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(), nullable=False))
    op.create_index('ix_room_spins_room_id', 'room_spins', ['room_id'])
    op.create_index('ix_room_spins_user_id', 'room_spins', ['user_id'])
    for table in ('events', 'event_templates'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('split_size', sa.Integer(), nullable=True))


def downgrade():
    for table in ('event_templates', 'events'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('split_size')
    op.drop_table('room_spins')
    op.drop_table('topic_slots')
    op.drop_table('wheel_questions')
    op.drop_table('question_topics')
