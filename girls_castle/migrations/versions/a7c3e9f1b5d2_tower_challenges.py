"""tower challenges: monthly speaking challenge between students, by level

Revision ID: a7c3e9f1b5d2
Revises: f4d8b1c6a3e9
Create Date: 2026-12-28 01:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = 'a7c3e9f1b5d2'
down_revision = 'f4d8b1c6a3e9'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'tower_challenges',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('title_ar', sa.String(length=120), nullable=False),
        sa.Column('title_en', sa.String(length=120), nullable=False),
        sa.Column('starts_on', sa.Date(), nullable=False),
        sa.Column('weeks', sa.Integer(), nullable=False),
        sa.Column('weekdays', sa.String(length=20), nullable=False),
        sa.Column('local_time', sa.String(length=5), nullable=False),
        sa.Column('duration_minutes', sa.Integer(), nullable=False),
        sa.Column('capacity', sa.Integer(), nullable=False),
        sa.Column('min_per_week', sa.Integer(), nullable=False),
        sa.Column('is_published', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name='fk_tower_challenges_creator', ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'))
    op.create_table(
        'tower_cards',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('challenge_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('track', sa.String(length=8), nullable=True),
        sa.Column('number', sa.Integer(), nullable=False),
        sa.Column('title_ar', sa.String(length=160), nullable=False),
        sa.Column('title_en', sa.String(length=160), nullable=False),
        sa.Column('questions', sa.Text(), nullable=True),
        sa.Column('words', sa.Text(), nullable=True),
        sa.Column('practice_ar', sa.Text(), nullable=True),
        sa.Column('practice_en', sa.Text(), nullable=True),
        sa.Column('starts_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['challenge_id'], ['tower_challenges.id'], name='fk_tower_cards_challenge', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_tower_cards_challenge_id', 'tower_cards', ['challenge_id'])
    op.create_table(
        'tower_seats',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('challenge_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('track', sa.String(length=8), nullable=False),
        sa.Column('told', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['challenge_id'], ['tower_challenges.id'], name='fk_tower_seats_challenge', ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_tower_seats_user', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('challenge_id', 'user_id', name='uq_tower_seat'))
    op.create_index('ix_tower_seats_challenge_id', 'tower_seats', ['challenge_id'])
    op.create_index('ix_tower_seats_user_id', 'tower_seats', ['user_id'])
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tower_card_id', sa.Integer(), nullable=True))
        batch_op.create_unique_constraint('uq_events_tower_card', ['tower_card_id'])
        batch_op.create_foreign_key('fk_events_tower_card', 'tower_cards', ['tower_card_id'], ['id'], ondelete='SET NULL')
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.add_column(sa.Column('extended', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('room_members', schema=None) as batch_op:
        batch_op.add_column(sa.Column('wants_more', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade():
    with op.batch_alter_table('room_members', schema=None) as batch_op:
        batch_op.drop_column('wants_more')
    with op.batch_alter_table('practice_rooms', schema=None) as batch_op:
        batch_op.drop_column('extended')
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_constraint('fk_events_tower_card', type_='foreignkey')
        batch_op.drop_constraint('uq_events_tower_card', type_='unique')
        batch_op.drop_column('tower_card_id')
    op.drop_table('tower_seats')
    op.drop_table('tower_cards')
    op.drop_table('tower_challenges')
