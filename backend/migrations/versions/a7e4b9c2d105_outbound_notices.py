"""Tabla de avisos salientes (email / WhatsApp)

Revision ID: a7e4b9c2d105
Revises: d5a1f3c8e620
Create Date: 2026-11-28

"""
from alembic import op
import sqlalchemy as sa


revision = "a7e4b9c2d105"
down_revision = "d5a1f3c8e620"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "outbound_notices",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("client_id", sa.BigInteger(), nullable=False),
        sa.Column("invoice_id", sa.BigInteger(), nullable=True),
        sa.Column("payment_id", sa.BigInteger(), nullable=True),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("notice_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("to_address", sa.String(length=200), nullable=True),
        sa.Column("provider_message_id", sa.String(length=120), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("payload_json", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("dedupe_key", sa.String(length=191), nullable=False),
        sa.Column("trigger", sa.String(length=24), nullable=False),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"]),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"]),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key"),
    )
    op.create_index(op.f("ix_outbound_notices_created_at"), "outbound_notices", ["created_at"], unique=False)
    op.create_index(op.f("ix_outbound_notices_client_id"), "outbound_notices", ["client_id"], unique=False)
    op.create_index(op.f("ix_outbound_notices_invoice_id"), "outbound_notices", ["invoice_id"], unique=False)
    op.create_index(op.f("ix_outbound_notices_payment_id"), "outbound_notices", ["payment_id"], unique=False)
    op.create_index(op.f("ix_outbound_notices_channel"), "outbound_notices", ["channel"], unique=False)
    op.create_index(op.f("ix_outbound_notices_notice_type"), "outbound_notices", ["notice_type"], unique=False)
    op.create_index(op.f("ix_outbound_notices_status"), "outbound_notices", ["status"], unique=False)
    op.create_index(op.f("ix_outbound_notices_dedupe_key"), "outbound_notices", ["dedupe_key"], unique=False)


def downgrade():
    op.drop_index(op.f("ix_outbound_notices_dedupe_key"), table_name="outbound_notices")
    op.drop_index(op.f("ix_outbound_notices_status"), table_name="outbound_notices")
    op.drop_index(op.f("ix_outbound_notices_notice_type"), table_name="outbound_notices")
    op.drop_index(op.f("ix_outbound_notices_channel"), table_name="outbound_notices")
    op.drop_index(op.f("ix_outbound_notices_payment_id"), table_name="outbound_notices")
    op.drop_index(op.f("ix_outbound_notices_invoice_id"), table_name="outbound_notices")
    op.drop_index(op.f("ix_outbound_notices_client_id"), table_name="outbound_notices")
    op.drop_index(op.f("ix_outbound_notices_created_at"), table_name="outbound_notices")
    op.drop_table("outbound_notices")
