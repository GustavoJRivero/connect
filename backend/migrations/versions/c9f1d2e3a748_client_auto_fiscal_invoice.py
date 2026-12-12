"""clientes: facturación fiscal automática (A/B en el ciclo de facturación)

Revision ID: c9f1d2e3a748
Revises: b8e0a2c4d637
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "c9f1d2e3a748"
down_revision = "b8e0a2c4d637"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("auto_fiscal_invoice", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade():
    with op.batch_alter_table("clients", schema=None) as batch_op:
        batch_op.drop_column("auto_fiscal_invoice")
