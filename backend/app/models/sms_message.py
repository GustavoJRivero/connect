from datetime import datetime

from ..extensions import db


class SmsMessage(db.Model):
    """SMS enviado (o intentado) por SMS Gateway."""

    __tablename__ = "sms_messages"
    __table_args__ = (
        # Un solo recordatorio por cliente y por día. Las pruebas no tienen cliente.
        db.UniqueConstraint("client_id", "send_date", name="uq_sms_messages_client_day"),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    send_date = db.Column(db.Date, nullable=False, index=True)  # día local

    client_id = db.Column(
        db.BigInteger, db.ForeignKey("clients.id", ondelete="CASCADE"), nullable=True, index=True
    )
    client_name = db.Column(db.String(200), nullable=True)
    kind = db.Column(db.String(16), nullable=False, default="REMINDER")  # REMINDER / TEST

    phone = db.Column(db.String(20), nullable=False)
    body = db.Column(db.Text, nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=True)

    # PENDING / SENT / FAILED / UNKNOWN / SIMULATED
    status = db.Column(db.String(16), nullable=False, default="PENDING", index=True)
    provider_id = db.Column(db.String(64), nullable=True)
    error = db.Column(db.String(500), nullable=True)
