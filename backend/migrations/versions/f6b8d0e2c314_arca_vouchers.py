"""contabilidad: comprobantes importados de ARCA (Mis Comprobantes)

Revision ID: f6b8d0e2c314
Revises: e5a7c9d1b203
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "f6b8d0e2c314"
down_revision = "e5a7c9d1b203"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "arca_vouchers",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("voucher_date", sa.Date(), nullable=False),
        sa.Column("type_code", sa.Integer(), nullable=False),
        sa.Column("letter", sa.String(length=2), nullable=True),
        sa.Column("is_credit_note", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("type_label", sa.String(length=80), nullable=True),
        sa.Column("point_of_sale", sa.Integer(), nullable=False),
        sa.Column("number", sa.BigInteger(), nullable=False),
        sa.Column("cae", sa.String(length=32), nullable=True),
        sa.Column("counterparty_doc", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("counterparty_name", sa.String(length=200), nullable=True),
        sa.Column("net_taxed", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("net_untaxed", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("exempt", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("other_taxes", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("iva_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("total", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("iva_breakdown", sa.Text(), nullable=True),
        sa.Column("ignored", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ignore_note", sa.String(length=255), nullable=True),
        sa.Column("imported_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.UniqueConstraint(
            "direction", "counterparty_doc", "type_code", "point_of_sale", "number", name="uq_arca_voucher_key"
        ),
    )
    op.create_index("ix_arca_vouchers_direction", "arca_vouchers", ["direction"])
    op.create_index("ix_arca_vouchers_voucher_date", "arca_vouchers", ["voucher_date"])


def downgrade():
    op.drop_table("arca_vouchers")
