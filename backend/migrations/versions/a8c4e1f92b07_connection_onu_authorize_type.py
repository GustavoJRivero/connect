"""tipo de ONU para autorizar, definido al crear el pedido

Revision ID: a8c4e1f92b07
Revises: d5a1f3c8e620
Create Date: 2026-11-28

"""
from alembic import op
import sqlalchemy as sa


revision = "a8c4e1f92b07"
down_revision = "e8c1a4b7d206"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("connections", sa.Column("onu_authorize_type", sa.String(length=120), nullable=True))


def downgrade():
    op.drop_column("connections", "onu_authorize_type")
