from datetime import datetime

from sqlalchemy.dialects import mysql

from ..extensions import db


class SmsMessage(db.Model):
    """SMS enviado (o intentado) por SMS Gateway."""

    __tablename__ = "sms_messages"
    __table_args__ = (
        db.UniqueConstraint("client_id", "send_date", "dedup_body", name="uq_sms_client_day_body"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    send_date = db.Column(db.Date, nullable=False, index=True)  # día local

    client_id = db.Column(
        db.BigInteger, db.ForeignKey("clients.id", ondelete="CASCADE"), nullable=True, index=True
    )
    client_name = db.Column(db.String(200), nullable=True)
    kind = db.Column(db.String(16), nullable=False, default="REMINDER")  # REMINDER / TEST / PORTAL

    phone = db.Column(db.String(20), nullable=False)
    body = db.Column(db.Text, nullable=False)
    # Hasta 3 SMS GSM. Un fallo confirmado no bloquea un nuevo intento.
    dedup_body = db.Column(
        db.String(459).with_variant(mysql.VARCHAR(459, charset="utf8mb4", collation="utf8mb4_bin"), "mysql"),
        db.Computed("CASE WHEN status <> 'FAILED' THEN body END"),
    )
    amount = db.Column(db.Numeric(12, 2), nullable=True)

    # PENDING / SENT / FAILED / UNKNOWN / SIMULATED
    status = db.Column(db.String(16), nullable=False, default="PENDING", index=True)
    provider_id = db.Column(db.String(64), nullable=True)
    error = db.Column(db.String(500), nullable=True)
