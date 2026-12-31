"""Evita repetir el mismo texto por cliente y día, sin bloquear otros SMS."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "k7f8a9b0c123"
down_revision = "j6e7f8a9b012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sms_messages", sa.Column(
        "dedup_body", mysql.VARCHAR(459, charset="utf8mb4", collation="utf8mb4_bin"),
        sa.Computed("CASE WHEN status <> 'FAILED' THEN body END"),
    ))
    op.create_unique_constraint("uq_sms_client_day_body", "sms_messages", ["client_id", "send_date", "dedup_body"])
    op.drop_constraint("uq_sms_messages_client_day", "sms_messages", type_="unique")


def downgrade():
    # No borrar ni desvincular mensajes si ya no caben en el esquema anterior.
    duplicate = op.get_bind().execute(sa.text(
        "SELECT 1 FROM sms_messages WHERE client_id IS NOT NULL "
        "GROUP BY client_id, send_date HAVING COUNT(*) > 1 LIMIT 1"
    )).first()
    if duplicate:
        raise RuntimeError("Hay varios SMS por cliente y día. Archivá los mensajes adicionales antes de revertir.")
    op.create_unique_constraint("uq_sms_messages_client_day", "sms_messages", ["client_id", "send_date"])
    op.drop_constraint("uq_sms_client_day_body", "sms_messages", type_="unique")
    op.drop_column("sms_messages", "dedup_body")
