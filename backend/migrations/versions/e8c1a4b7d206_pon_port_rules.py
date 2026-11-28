"""Reglas de CVLAN por tarjeta y puerto PON

Revision ID: e8c1a4b7d206
Revises: d5a1f3c8e620
Create Date: 2026-11-25

"""
from alembic import op
import sqlalchemy as sa


revision = "e8c1a4b7d206"
down_revision = "d5a1f3c8e620"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pon_port_rules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("server_id", sa.BigInteger(), sa.ForeignKey("mikrotik_servers.id"), nullable=False),
        sa.Column("board", sa.Integer(), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("cvlan", sa.Integer(), nullable=False),
        sa.UniqueConstraint("board", "port", name="uq_pon_board_port"),
    )
    op.create_index("ix_pon_port_rules_server_id", "pon_port_rules", ["server_id"])


def downgrade():
    op.drop_index("ix_pon_port_rules_server_id", table_name="pon_port_rules")
    op.drop_table("pon_port_rules")
