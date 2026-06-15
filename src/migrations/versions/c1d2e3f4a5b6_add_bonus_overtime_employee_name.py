"""Add bonus, overtime, employee_name to payroll_records

Revision ID: c1d2e3f4a5b6
Revises: bbfeca3a655b
Create Date: 2026-06-08 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c1d2e3f4a5b6'
down_revision = 'bbfeca3a655b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('payroll_records', schema=None) as batch_op:
        batch_op.add_column(sa.Column('employee_name', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('bonus', sa.Numeric(12, 2), nullable=True))
        batch_op.add_column(sa.Column('overtime', sa.Numeric(12, 2), nullable=True))


def downgrade():
    with op.batch_alter_table('payroll_records', schema=None) as batch_op:
        batch_op.drop_column('overtime')
        batch_op.drop_column('bonus')
        batch_op.drop_column('employee_name')
