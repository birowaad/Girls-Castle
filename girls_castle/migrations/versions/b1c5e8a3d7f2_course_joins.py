"""Free Tower 2 courses she started (course_joins)

Revision ID: b1c5e8a3d7f2
Revises: a9d4f2c7e3b1
Create Date: 2026-12-20 10:00:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'b1c5e8a3d7f2'
down_revision = 'a9d4f2c7e3b1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('course_joins',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False),
                    sa.Column('program_id', sa.Integer(), nullable=False),
                    sa.Column('created_at', sa.DateTime(), nullable=False),
                    sa.Column('updated_at', sa.DateTime(), nullable=False),
                    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_course_joins_user', ondelete='CASCADE'),
                    sa.ForeignKeyConstraint(['program_id'], ['programs.id'], name='fk_course_joins_program', ondelete='CASCADE'),
                    sa.PrimaryKeyConstraint('id'),
                    sa.UniqueConstraint('user_id', 'program_id', name='uq_course_join_user_program'))
    with op.batch_alter_table('course_joins', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_course_joins_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_course_joins_program_id'), ['program_id'], unique=False)
    # members who already studied a lesson of a free course keep it in their list
    op.execute("""
        INSERT INTO course_joins (user_id, program_id, created_at, updated_at)
        SELECT lp.user_id, m.program_id, MIN(lp.created_at), MIN(lp.created_at)
        FROM lesson_progress lp
        JOIN lessons l ON l.id = lp.lesson_id
        JOIN course_modules m ON m.id = l.module_id
        JOIN programs p ON p.id = m.program_id
        WHERE p.tower = 2
        GROUP BY lp.user_id, m.program_id
    """)


def downgrade():
    with op.batch_alter_table('course_joins', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_course_joins_program_id'))
        batch_op.drop_index(batch_op.f('ix_course_joins_user_id'))
    op.drop_table('course_joins')
