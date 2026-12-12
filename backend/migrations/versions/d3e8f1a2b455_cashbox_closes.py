"""caja: rendiciones (cierres) con aprobación de administrador

Revision ID: d3e8f1a2b455
Revises: c1a0b5d7e921
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "d3e8f1a2b455"
down_revision = "c1a0b5d7e921"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cash_closes",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("cash_payments", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("cash_manual_incomes", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("cash_expenses", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("to_render", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("counted_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("difference", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="PENDING"),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("decision_note", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_cash_closes_from_date", "cash_closes", ["from_date"])
    op.create_index("ix_cash_closes_to_date", "cash_closes", ["to_date"])
    op.create_index("ix_cash_closes_status", "cash_closes", ["status"])
    op.create_index("ix_cash_closes_created_by_user_id", "cash_closes", ["created_by_user_id"])


def downgrade():
    op.drop_table("cash_closes")
