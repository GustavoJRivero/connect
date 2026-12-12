"""caja: retención/percepción de IVA sufrida en facturas de gastos

Revision ID: a7d9f1b3c526
Revises: f6b8d0e2c314
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "a7d9f1b3c526"
down_revision = "f6b8d0e2c314"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("cash_expenses", sa.Column("iva_withholding", sa.Numeric(12, 2), nullable=True))


def downgrade():
    op.drop_column("cash_expenses", "iva_withholding")
