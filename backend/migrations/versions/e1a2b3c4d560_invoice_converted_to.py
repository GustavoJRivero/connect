"""invoices: converted_to_invoice_id (X convertidos a factura fiscal)

Revision ID: e1a2b3c4d560
Revises: d0e1f2a3b459
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "e1a2b3c4d560"
down_revision = "d0e1f2a3b459"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("invoices", schema=None) as batch_op:
        batch_op.add_column(sa.Column("converted_to_invoice_id", sa.BigInteger(), nullable=True))
        batch_op.create_index(
            "ix_invoices_converted_to_invoice_id",
            ["converted_to_invoice_id"],
            unique=False,
        )
        batch_op.create_foreign_key(
            "fk_invoices_converted_to_invoice_id",
            "invoices",
            ["converted_to_invoice_id"],
            ["id"],
        )


def downgrade():
    with op.batch_alter_table("invoices", schema=None) as batch_op:
        batch_op.drop_constraint("fk_invoices_converted_to_invoice_id", type_="foreignkey")
        batch_op.drop_index("ix_invoices_converted_to_invoice_id")
        batch_op.drop_column("converted_to_invoice_id")
