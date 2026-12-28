"""plans: mostrar en website

Los planes existentes quedan visibles para no cambiar lo que ya muestra la landing.

Revision ID: i5d6e7f8a901
Revises: h4c5d6e7f890
Create Date: 2026-12-27

"""
from alembic import op
import sqlalchemy as sa


revision = "i5d6e7f8a901"
down_revision = "h4c5d6e7f890"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "plans",
        sa.Column("show_on_website", sa.Boolean(), nullable=False, server_default=sa.text("1")),
    )


def downgrade():
    op.drop_column("plans", "show_on_website")
