"""session time runs from her first entry: short absences count (app/journey.py), also in the sessions already held

Revision ID: f2b7d4a9c1e6
Revises: a9d2e7c4b8f1
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa


revision = 'f2b7d4a9c1e6'
down_revision = 'a9d2e7c4b8f1'
branch_labels = None
depends_on = None

ABSENCE_MAX = 10 * 60      # the values of app/journey.py on this date
SESSION_MAX = 4 * 3600


def past_absences(rows):
    """rows: (id, user_id, room_id, started_at, last_beat, seconds). Until now each entry was a row of its own and the
    time between two entries was lost. Returns {row id: (away, bridged)} for the last entry of each visit."""
    by_user = {}
    for r in rows:
        if r.seconds > 0:
            by_user.setdefault(r.user_id, []).append(r)
    out = {}
    for mine in by_user.values():
        rooms = {}
        for r in sorted(mine, key=lambda r: (r.started_at, r.id)):
            rooms.setdefault(r.room_id, []).append(r)
        for room_id, visits in rooms.items():
            if room_id is None:
                continue
            away, connected, prev = 0, 0, None
            for r in visits + [None]:
                gap = (r.started_at - prev.last_beat).total_seconds() if r and prev else None
                if prev and (r is None or gap > ABSENCE_MAX):       # the visit ended with prev
                    bridged = min(away, connected, max(SESSION_MAX - connected, 0))
                    if away:
                        out[prev.id] = (away, bridged)
                    away, connected = 0, 0
                elif prev and gap > 0 and not any(o.room_id != room_id and o.started_at < r.started_at
                                                  and o.last_beat > prev.last_beat for o in mine):
                    away += int(gap)      # not in another room (a breakout room) meanwhile: that time is counted there
                if r:
                    connected, prev = connected + r.seconds, r
    return out


def upgrade():
    with op.batch_alter_table('voice_sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('counted_to', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('away_seconds', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('bridged_seconds', sa.Integer(), server_default='0', nullable=False))
    vs = sa.table('voice_sessions', sa.column('id', sa.Integer), sa.column('user_id', sa.Integer),
                  sa.column('room_id', sa.Integer), sa.column('started_at', sa.DateTime),
                  sa.column('last_beat', sa.DateTime), sa.column('seconds', sa.Integer),
                  sa.column('counted_to', sa.DateTime), sa.column('away_seconds', sa.Integer),
                  sa.column('bridged_seconds', sa.Integer))
    conn = op.get_bind()
    conn.execute(vs.update().where(vs.c.seconds > 0).values(counted_to=vs.c.last_beat))
    rows = conn.execute(sa.select(vs.c.id, vs.c.user_id, vs.c.room_id, vs.c.started_at, vs.c.last_beat,
                                  vs.c.seconds)).fetchall()
    for row_id, (away, bridged) in past_absences(rows).items():
        conn.execute(vs.update().where(vs.c.id == row_id)
                     .values(away_seconds=away, bridged_seconds=bridged, seconds=vs.c.seconds + bridged))


def downgrade():
    op.execute(sa.text("UPDATE voice_sessions SET seconds = seconds - bridged_seconds"))
    with op.batch_alter_table('voice_sessions', schema=None) as batch_op:
        batch_op.drop_column('bridged_seconds')
        batch_op.drop_column('away_seconds')
        batch_op.drop_column('counted_to')
