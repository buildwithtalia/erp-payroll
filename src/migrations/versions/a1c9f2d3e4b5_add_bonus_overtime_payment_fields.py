"""Add bonus, overtime, and payment fields to payroll_records

Revision ID: a1c9f2d3e4b5
Revises: bbfeca3a655b
Create Date: 2026-06-09 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'a1c9f2d3e4b5'
down_revision = 'bbfeca3a655b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('payroll_records', schema=None) as batch_op:
        batch_op.add_column(sa.Column('bonus', sa.Numeric(12, 2), nullable=True, server_default='0'))
        batch_op.add_column(sa.Column('overtime', sa.Numeric(12, 2), nullable=True, server_default='0'))
        batch_op.add_column(sa.Column('overtime_pay', sa.Numeric(12, 2), nullable=True, server_default='0'))
        batch_op.add_column(sa.Column('payment_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('payment_method', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('approved_by', sa.String(), nullable=True))


def downgrade():
    with op.batch_alter_table('payroll_records', schema=None) as batch_op:
        batch_op.drop_column('approved_by')
        batch_op.drop_column('payment_method')
        batch_op.drop_column('payment_date')
        batch_op.drop_column('overtime_pay')
        batch_op.drop_column('overtime')
        batch_op.drop_column('bonus')
