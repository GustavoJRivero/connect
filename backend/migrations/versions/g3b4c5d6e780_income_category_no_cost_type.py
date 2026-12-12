"""ingresos: categorías sin CF/CV

Revision ID: g3b4c5d6e780
Revises: f2a3b4c5d670
Create Date: 2026-12-12

"""
from alembic import op
import sqlalchemy as sa


revision = "g3b4c5d6e780"
down_revision = "f2a3b4c5d670"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("cash_categories", schema=None) as batch_op:
        batch_op.alter_column(
            "cost_type",
            existing_type=sa.String(length=2),
            nullable=True,
        )
    op.execute("UPDATE cash_categories SET cost_type = NULL WHERE kind = 'INCOME'")
    op.execute("UPDATE cash_incomes SET cost_type = NULL")


def downgrade():
    op.execute("UPDATE cash_categories SET cost_type = 'CV' WHERE cost_type IS NULL")
    with op.batch_alter_table("cash_categories", schema=None) as batch_op:
        batch_op.alter_column(
            "cost_type",
            existing_type=sa.String(length=2),
            nullable=False,
        )
