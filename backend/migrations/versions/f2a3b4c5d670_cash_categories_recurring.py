"""categorías CF/CV y gastos fijos mensuales pendientes

Revision ID: f2a3b4c5d670
Revises: e1a2b3c4d560
Create Date: 2026-12-12

"""
from alembic import op
import sqlalchemy as sa


revision = "f2a3b4c5d670"
down_revision = "e1a2b3c4d560"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cash_categories",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("cost_type", sa.String(length=2), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "cash_recurring_expenses",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("category_id", sa.BigInteger(), sa.ForeignKey("cash_categories.id"), nullable=False),
        sa.Column("detail", sa.String(length=500), nullable=False),
        sa.Column("default_amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("payment_method", sa.String(length=16), nullable=False, server_default="CASH"),
        sa.Column("day_of_month", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_cash_recurring_expenses_category_id", "cash_recurring_expenses", ["category_id"])

    with op.batch_alter_table("cash_expenses", schema=None) as batch_op:
        batch_op.add_column(sa.Column("category_id", sa.BigInteger(), nullable=True))
        batch_op.add_column(sa.Column("cost_type", sa.String(length=2), nullable=True))
        batch_op.add_column(sa.Column("recurring_id", sa.BigInteger(), nullable=True))
        batch_op.add_column(sa.Column("amount_pending", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.create_index("ix_cash_expenses_category_id", ["category_id"])
        batch_op.create_index("ix_cash_expenses_recurring_id", ["recurring_id"])
        batch_op.create_foreign_key("fk_cash_expenses_category_id", "cash_categories", ["category_id"], ["id"])
        batch_op.create_foreign_key(
            "fk_cash_expenses_recurring_id", "cash_recurring_expenses", ["recurring_id"], ["id"]
        )

    with op.batch_alter_table("cash_incomes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("category_id", sa.BigInteger(), nullable=True))
        batch_op.add_column(sa.Column("cost_type", sa.String(length=2), nullable=True))
        batch_op.create_index("ix_cash_incomes_category_id", ["category_id"])
        batch_op.create_foreign_key("fk_cash_incomes_category_id", "cash_categories", ["category_id"], ["id"])


def downgrade():
    with op.batch_alter_table("cash_incomes", schema=None) as batch_op:
        batch_op.drop_constraint("fk_cash_incomes_category_id", type_="foreignkey")
        batch_op.drop_index("ix_cash_incomes_category_id")
        batch_op.drop_column("cost_type")
        batch_op.drop_column("category_id")

    with op.batch_alter_table("cash_expenses", schema=None) as batch_op:
        batch_op.drop_constraint("fk_cash_expenses_recurring_id", type_="foreignkey")
        batch_op.drop_constraint("fk_cash_expenses_category_id", type_="foreignkey")
        batch_op.drop_index("ix_cash_expenses_recurring_id")
        batch_op.drop_index("ix_cash_expenses_category_id")
        batch_op.drop_column("amount_pending")
        batch_op.drop_column("recurring_id")
        batch_op.drop_column("cost_type")
        batch_op.drop_column("category_id")

    op.drop_index("ix_cash_recurring_expenses_category_id", table_name="cash_recurring_expenses")
    op.drop_table("cash_recurring_expenses")
    op.drop_table("cash_categories")
