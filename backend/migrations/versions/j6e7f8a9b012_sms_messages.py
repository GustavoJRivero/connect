"""sms_messages: recordatorios de pago por SMS

Revision ID: j6e7f8a9b012
Revises: i5d6e7f8a901
Create Date: 2026-12-28

"""
from alembic import op
import sqlalchemy as sa


revision = "j6e7f8a9b012"
down_revision = "i5d6e7f8a901"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sms_messages",
        sa.Column("id", sa.BigInteger(), nullable=False, autoincrement=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("send_date", sa.Date(), nullable=False),
        sa.Column("client_id", sa.BigInteger(), nullable=True),
        sa.Column("client_name", sa.String(length=200), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("provider_id", sa.String(length=64), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.ForeignKeyConstraint(["client_id"], ["clients.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_id", "send_date", name="uq_sms_messages_client_day"),
    )
    op.create_index("ix_sms_messages_created_at", "sms_messages", ["created_at"])
    op.create_index("ix_sms_messages_send_date", "sms_messages", ["send_date"])
    op.create_index("ix_sms_messages_client_id", "sms_messages", ["client_id"])
    op.create_index("ix_sms_messages_status", "sms_messages", ["status"])


def downgrade():
    op.drop_table("sms_messages")
