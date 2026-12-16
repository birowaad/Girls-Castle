"""book club: books, reading schedule, readers; book PDFs and book discussions; stories copied in as short reads

Revision ID: b1c4d7e9f2a3
Revises: a3b8d5e2c917
Create Date: 2026-12-16 12:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b1c4d7e9f2a3'
down_revision = 'a3b8d5e2c917'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('books',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=8), server_default='book', nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('author', sa.String(length=160), nullable=True),
    sa.Column('level', sa.String(length=4), nullable=False),
    sa.Column('status', sa.String(length=10), server_default='upcoming', nullable=False),
    sa.Column('summary_en', sa.Text(), nullable=True),
    sa.Column('summary_ar', sa.Text(), nullable=True),
    sa.Column('body', sa.Text(), nullable=True),
    sa.Column('glossary', sa.Text(), nullable=True),
    sa.Column('questions', sa.Text(), nullable=True),
    sa.Column('rights', sa.String(length=16), nullable=True),
    sa.Column('rights_note', sa.String(length=300), nullable=True),
    sa.Column('external_url', sa.String(length=500), nullable=True),
    sa.Column('allow_download', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('is_published', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('legacy_story_id', sa.Integer(), nullable=True),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], name='fk_books_creator', ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('legacy_story_id')
    )
    with op.batch_alter_table('books', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_books_kind'), ['kind'], unique=False)
        batch_op.create_index(batch_op.f('ix_books_level'), ['level'], unique=False)

    op.create_table('book_parts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('book_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('start_page', sa.Integer(), nullable=True),
    sa.Column('end_page', sa.Integer(), nullable=True),
    sa.Column('read_by', sa.Date(), nullable=True),
    sa.Column('questions', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['books.id'], name='fk_book_parts_book', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('book_parts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_book_parts_book_id'), ['book_id'], unique=False)

    op.create_table('book_readers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('book_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('done_parts', sa.String(length=500), server_default='', nullable=False),
    sa.Column('last_page', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['book_id'], ['books.id'], name='fk_book_readers_book', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_book_readers_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('book_id', 'user_id', name='uq_book_reader')
    )
    with op.batch_alter_table('book_readers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_book_readers_book_id'), ['book_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_book_readers_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('lesson_files', schema=None) as batch_op:
        batch_op.alter_column('lesson_id', existing_type=sa.Integer(), nullable=True)
        batch_op.add_column(sa.Column('book_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_lesson_files_book_id'), ['book_id'], unique=False)
        batch_op.create_foreign_key('fk_lesson_files_book', 'books', ['book_id'], ['id'], ondelete='CASCADE')

    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('book_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('book_part_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_events_book_id'), ['book_id'], unique=False)
        batch_op.create_foreign_key('fk_events_book', 'books', ['book_id'], ['id'], ondelete='SET NULL')
        batch_op.create_foreign_key('fk_events_book_part', 'book_parts', ['book_part_id'], ['id'], ondelete='SET NULL')

    # Copy every story into the club as a short read. The stories table stays as it is (nothing is lost).
    op.execute(
        "INSERT INTO books (kind, title, level, status, body, glossary, questions, rights, position, is_published, "
        "legacy_story_id, allow_download, created_at, updated_at) "
        "SELECT 'short', title, level, 'finished', body, glossary, questions, 'own', position, is_published, "
        "id, false, created_at, updated_at FROM stories"
    )


def downgrade():
    with op.batch_alter_table('events', schema=None) as batch_op:
        batch_op.drop_constraint('fk_events_book_part', type_='foreignkey')
        batch_op.drop_constraint('fk_events_book', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_events_book_id'))
        batch_op.drop_column('book_part_id')
        batch_op.drop_column('book_id')
    op.execute("DELETE FROM lesson_files WHERE book_id IS NOT NULL")
    with op.batch_alter_table('lesson_files', schema=None) as batch_op:
        batch_op.drop_constraint('fk_lesson_files_book', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_lesson_files_book_id'))
        batch_op.drop_column('book_id')
        batch_op.alter_column('lesson_id', existing_type=sa.Integer(), nullable=False)
    op.drop_table('book_readers')
    op.drop_table('book_parts')
    op.drop_table('books')
