"""caja: gastos con comprobante e ingresos manuales

Revision ID: c1a0b5d7e921
Revises: b7e2c4a91d30
Create Date: 2026-12-10

"""
from alembic import op
import sqlalchemy as sa


revision = "c1a0b5d7e921"
down_revision = "b7e2c4a91d30"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cash_expenses",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("loaded_on", sa.Date(), nullable=False),
        sa.Column("spent_at", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("detail", sa.String(length=500), nullable=False),
        sa.Column("payment_method", sa.String(length=16), nullable=False, server_default="CASH"),
        sa.Column("receipt_kind", sa.String(length=16), nullable=False),
        sa.Column("invoice_number", sa.String(length=32), nullable=True),
        sa.Column("issuer_cuit", sa.String(length=11), nullable=True),
        sa.Column("receipt_path", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="APPROVED"),
        sa.Column("over_limit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("decision_note", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_cash_expenses_loaded_on", "cash_expenses", ["loaded_on"])
    op.create_index("ix_cash_expenses_spent_at", "cash_expenses", ["spent_at"])
    op.create_index("ix_cash_expenses_issuer_cuit", "cash_expenses", ["issuer_cuit"])
    op.create_index("ix_cash_expenses_status", "cash_expenses", ["status"])
    op.create_index("ix_cash_expenses_created_by_user_id", "cash_expenses", ["created_by_user_id"])

    op.create_table(
        "cash_incomes",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("received_at", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False, server_default="CASH"),
        sa.Column("detail", sa.String(length=500), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_cash_incomes_received_at", "cash_incomes", ["received_at"])
    op.create_index("ix_cash_incomes_created_by_user_id", "cash_incomes", ["created_by_user_id"])


def downgrade():
    op.drop_table("cash_incomes")
    op.drop_table("cash_expenses")
