"""Task deadlines move to 08:00 Sudan time: the next morning, the summary on its due day

Revision ID: b5e8d1c3f7a6
Revises: a7c3e9d1b5f4
Create Date: 2026-12-26 16:30:00

Data only: gives the weekly plan's lessons already dated for a batch the deadline app/courses/week_plan.py now works
out. A lesson whose new deadline has already passed keeps its old one, so nothing becomes late because of the change,
and what students sent (marks, points, "late") is not touched.
"""
import json
from datetime import datetime, time, timedelta, timezone

from alembic import op
import sqlalchemy as sa


revision = 'b5e8d1c3f7a6'
down_revision = 'a7c3e9d1b5f4'
branch_labels = None
depends_on = None

RIYADH, DUE_UTC = timedelta(hours=3), time(6, 0)      # 08:00 in Sudan (UTC+2)
THURSDAY = 3

lessons = sa.table("lessons", sa.column("id", sa.Integer), sa.column("module_id", sa.Integer), sa.column("slot", sa.String),
                   sa.column("week_no", sa.Integer), sa.column("publish_at", sa.DateTime), sa.column("due_at", sa.DateTime))
modules = sa.table("course_modules", sa.column("id", sa.Integer), sa.column("program_id", sa.Integer))
programs = sa.table("programs", sa.column("id", sa.Integer), sa.column("week_plan", sa.Text))


def new_due(slot, publish_at, week_plan):
    opened = (publish_at + RIYADH).date()
    days = 1
    if slot == "presentation":
        try:
            due_day = json.loads(week_plan or "{}").get("pres_due", THURSDAY)
        except ValueError:
            due_day = THURSDAY
        days = (due_day - opened.weekday()) % 7 or 7
    return datetime.combine(opened + timedelta(days=days), DUE_UTC)


def move(conn, now):
    rows = conn.execute(
        sa.select(lessons.c.id, lessons.c.slot, lessons.c.publish_at, lessons.c.due_at, programs.c.week_plan)
        .select_from(lessons.join(modules, modules.c.id == lessons.c.module_id)
                     .join(programs, programs.c.id == modules.c.program_id))
        .where(lessons.c.week_no.isnot(None), lessons.c.slot.isnot(None), lessons.c.publish_at.isnot(None),
               lessons.c.due_at.isnot(None))).all()
    for row in rows:
        due = new_due(row.slot, row.publish_at, row.week_plan)
        if due > now and due != row.due_at:
            conn.execute(lessons.update().where(lessons.c.id == row.id).values(due_at=due))


def upgrade():
    move(op.get_bind(), datetime.now(timezone.utc).replace(tzinfo=None))


def downgrade():
    # No-op: the older code works with these deadlines, and saving the weekly plan there writes its own again.
    pass
