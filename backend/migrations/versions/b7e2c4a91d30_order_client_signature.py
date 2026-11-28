"""firma del cliente al cerrar la instalación

Revision ID: b7e2c4a91d30
Revises: a8c4e1f92b07
Create Date: 2026-11-28

"""
from alembic import op
import sqlalchemy as sa


revision = "b7e2c4a91d30"
down_revision = "a8c4e1f92b07"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("installation_orders", sa.Column("client_signature", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("installation_orders", "client_signature")
