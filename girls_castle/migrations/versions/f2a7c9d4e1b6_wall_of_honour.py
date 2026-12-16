"""wall of honour: celebrations, cheers and the show-on-honour setting

Revision ID: f2a7c9d4e1b6
Revises: c4e8a1d2f7b3
Create Date: 2026-12-16 08:10:00

"""
from alembic import op
import sqlalchemy as sa


revision = 'f2a7c9d4e1b6'
down_revision = 'c4e8a1d2f7b3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('show_on_honor', sa.Boolean(), server_default=sa.true(), nullable=False))
    op.create_table('celebrations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('scope', sa.String(length=10), server_default='platform', nullable=False),
    sa.Column('program_id', sa.Integer(), nullable=True),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('is_hidden', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_celebrations_user', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['program_id'], ['programs.id'], name='fk_celebrations_program', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'kind', 'code', 'program_id', name='uq_celebration')
    )
    with op.batch_alter_table('celebrations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_celebrations_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_celebrations_program_id'), ['program_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_celebrations_created_at'), ['created_at'], unique=False)
    op.create_table('celebration_cheers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('celebration_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['celebration_id'], ['celebrations.id'], name='fk_cheers_celebration', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_cheers_user', ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('celebration_id', 'user_id', name='uq_celebration_cheer')
    )
    with op.batch_alter_table('celebration_cheers', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_celebration_cheers_celebration_id'), ['celebration_id'], unique=False)


def downgrade():
    with op.batch_alter_table('celebration_cheers', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_celebration_cheers_celebration_id'))
    op.drop_table('celebration_cheers')
    with op.batch_alter_table('celebrations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_celebrations_created_at'))
        batch_op.drop_index(batch_op.f('ix_celebrations_program_id'))
        batch_op.drop_index(batch_op.f('ix_celebrations_user_id'))
    op.drop_table('celebrations')
    with op.batch_alter_table('member_profiles', schema=None) as batch_op:
        batch_op.drop_column('show_on_honor')
