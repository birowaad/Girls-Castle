"""streaks: the days each member opened the castle, days won back, longest streaks

Earlier visits were not kept day by day, so the days with something she did in the castle (a finished task, a voice
room, a message...) are written as visits: nobody starts from zero.

Revision ID: a1d7c4e9b2f6
Revises: f7b4d1a8c2e9
Create Date: 2026-12-28 11:00:00.000000

"""
from datetime import timedelta

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'a1d7c4e9b2f6'
down_revision = 'f7b4d1a8c2e9'
branch_labels = None
depends_on = None

SOURCES = [("users", "id", "last_seen_at"), ("users", "id", "last_login_at"), ("users", "id", "created_at"),
           ("lesson_progress", "user_id", "completed_at"), ("progress_records", "user_id", "created_at"),
           ("challenge_entries", "user_id", "done_at"), ("voice_sessions", "user_id", "started_at"),
           ("study_sessions", "user_id", "started_at"), ("coach_messages", "user_id", "created_at"),
           ("chat_messages", "user_id", "created_at"), ("posts", "author_id", "created_at"),
           ("comments", "author_id", "created_at"), ("circle_posts", "author_id", "created_at")]


def upgrade():
    days = op.create_table(
        'member_days',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(length=12), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_member_days_user', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'day', 'kind', name='uq_member_day'))
    op.create_table(
        'member_streaks',
        sa.Column('user_id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('visit_best', sa.Integer(), server_default='0', nullable=False),
        sa.Column('task_best', sa.Integer(), server_default='0', nullable=False),
        sa.Column('visit_cheered', sa.Integer(), server_default='0', nullable=False),
        sa.Column('task_cheered', sa.Integer(), server_default='0', nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_member_streaks_user', ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'))
    conn, seen = op.get_bind(), {}
    for table, who, when in SOURCES:
        t = sa.table(table, sa.column(who, sa.Integer), sa.column(when, sa.DateTime))
        for uid, at in conn.execute(sa.select(t.c[who], t.c[when]).where(t.c[when].isnot(None), t.c[who].isnot(None))):
            seen.setdefault((uid, (at + timedelta(hours=3)).date()), at)      # the platform's day (Riyadh)
    if seen:
        op.bulk_insert(days, [{"user_id": uid, "day": day, "kind": "visit", "created_at": at}
                              for (uid, day), at in sorted(seen.items())])


def downgrade():
    op.drop_table('member_streaks')
    op.drop_table('member_days')
