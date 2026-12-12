"""caja: percepción de IIBB sufrida en facturas de gastos

Revision ID: b8e0a2c4d637
Revises: a7d9f1b3c526
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "b8e0a2c4d637"
down_revision = "a7d9f1b3c526"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("cash_expenses", sa.Column("iibb_perception", sa.Numeric(12, 2), nullable=True))


def downgrade():
    op.drop_column("cash_expenses", "iibb_perception")