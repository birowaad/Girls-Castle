"""book club: weekly vote between two books, a starting list of real books, AI-written short reads hidden

Revision ID: d4a7c1e5b9f2
Revises: b1c4d7e9f2a3
Create Date: 2026-12-16 14:00:00

"""
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa


revision = 'd4a7c1e5b9f2'
down_revision = 'b1c4d7e9f2a3'
branch_labels = None
depends_on = None

# The starter titles written for the platform (stories_seed.py) — the ones hidden here.
STARTER_SHORTS = ["Amna's New Plant", "The Wrong Bus", "Grandmother's Recipe", "The Interview",
                  "A Message in English", "The Bridge Between Two Languages"]


def upgrade():
    op.create_table('book_votes',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('book_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['books.id'], name='fk_book_votes_book', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_book_votes_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('book_id', 'user_id', name='uq_book_vote')
    )
    with op.batch_alter_table('book_votes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_book_votes_book_id'), ['book_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_book_votes_user_id'), ['user_id'], unique=False)

    from app.book_catalog import CATALOG
    books = sa.table('books', sa.column('kind'), sa.column('title'), sa.column('author'), sa.column('level'),
                     sa.column('status'), sa.column('summary_en'), sa.column('summary_ar'), sa.column('questions'),
                     sa.column('rights'), sa.column('rights_note'), sa.column('external_url'),
                     sa.column('allow_download'), sa.column('position'), sa.column('is_published'),
                     sa.column('created_at'), sa.column('updated_at'))
    conn = op.get_bind()
    existing = {r[0] for r in conn.execute(sa.text("SELECT title FROM books WHERE kind = 'book'"))}
    voting = conn.execute(sa.text("SELECT COUNT(*) FROM books WHERE status = 'vote'")).scalar()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = []
    for i, b in enumerate(CATALOG):
        if b["title"] in existing:
            continue
        status = b["status"] if not voting else ("upcoming" if b["status"] == "vote" else b["status"])
        rows.append(dict(kind="book", title=b["title"], author=b["author"], level=b["level"], status=status,
                         summary_en=b["summary_en"], summary_ar=b["summary_ar"], questions=b["questions"],
                         rights=b["rights"], rights_note=b["rights_note"], external_url=b["external_url"],
                         allow_download=False, position=i + 1, is_published=True, created_at=now, updated_at=now))
    if rows:
        op.bulk_insert(books, rows)
    # Abeer asked for real books instead of the AI-written short reads: hide them (an admin can publish them again).
    conn.execute(sa.text("UPDATE books SET is_published = :f WHERE kind = 'short' AND title IN :titles")
                 .bindparams(sa.bindparam("titles", expanding=True), f=False), {"titles": STARTER_SHORTS})


def downgrade():
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE books SET is_published = :t WHERE kind = 'short' AND title IN :titles")
                 .bindparams(sa.bindparam("titles", expanding=True), t=True), {"titles": STARTER_SHORTS})
    op.drop_table('book_votes')
