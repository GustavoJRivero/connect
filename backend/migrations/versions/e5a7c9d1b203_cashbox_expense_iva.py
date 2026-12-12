"""caja: detalle de IVA en facturas de gastos (libro de IVA compras)

Revision ID: e5a7c9d1b203
Revises: d3e8f1a2b455
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "e5a7c9d1b203"
down_revision = "d3e8f1a2b455"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("cash_expenses", sa.Column("invoice_type", sa.String(length=1), nullable=True))
    op.add_column("cash_expenses", sa.Column("net_amount", sa.Numeric(12, 2), nullable=True))
    op.add_column("cash_expenses", sa.Column("iva_rate", sa.Numeric(5, 2), nullable=True))
    op.add_column("cash_expenses", sa.Column("iva_amount", sa.Numeric(12, 2), nullable=True))


def downgrade():
    op.drop_column("cash_expenses", "iva_amount")
    op.drop_column("cash_expenses", "iva_rate")
    op.drop_column("cash_expenses", "net_amount")
    op.drop_column("cash_expenses", "invoice_type")
