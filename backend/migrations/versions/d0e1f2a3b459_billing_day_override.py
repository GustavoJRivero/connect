"""billing_day nullable: NULL = día global; valor = override por conexión

Revision ID: d0e1f2a3b459
Revises: c9f1d2e3a748
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "d0e1f2a3b459"
down_revision = "c9f1d2e3a748"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("connections", schema=None) as batch_op:
        batch_op.alter_column(
            "billing_day",
            existing_type=sa.Integer(),
            nullable=True,
            existing_nullable=False,
        )

    conn = op.get_bind()
    mode = conn.execute(sa.text("SELECT value FROM settings WHERE `key` = 'billing.mode'")).scalar()
    # En modo global (por defecto) las conexiones pasan a heredar el día global.
    # Si estaba en individual, se conservan los días como override.
    if (str(mode or "GLOBAL")).upper() != "INDIVIDUAL":
        conn.execute(sa.text("UPDATE connections SET billing_day = NULL"))


def downgrade():
    conn = op.get_bind()
    # Rellenar nulos con el día global o 1 antes de volver a NOT NULL.
    global_day = conn.execute(
        sa.text("SELECT value FROM settings WHERE `key` = 'billing.global_day'")
    ).scalar()
    try:
        day = max(1, min(28, int(global_day or 1)))
    except (TypeError, ValueError):
        day = 1
    conn.execute(
        sa.text("UPDATE connections SET billing_day = :d WHERE billing_day IS NULL"),
        {"d": day},
    )
    with op.batch_alter_table("connections", schema=None) as batch_op:
        batch_op.alter_column(
            "billing_day",
            existing_type=sa.Integer(),
            nullable=False,
            existing_nullable=True,
        )
