from datetime import datetime

from ..extensions import db


class OutboundNotice(db.Model):
    """Aviso saliente a un cliente (email y/o WhatsApp)."""

    __tablename__ = "outbound_notices"

    id = db.Column(db.BigInteger, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    client_id = db.Column(db.BigInteger, db.ForeignKey("clients.id"), nullable=False, index=True)
    invoice_id = db.Column(db.BigInteger, db.ForeignKey("invoices.id"), nullable=True, index=True)
    payment_id = db.Column(db.BigInteger, db.ForeignKey("payments.id"), nullable=True, index=True)

    # EMAIL / WHATSAPP
    channel = db.Column(db.String(16), nullable=False, index=True)
    # INVOICE_ISSUED / DUE_SOON / OVERDUE / SERVICE_CUT / PAYMENT_RECEIVED
    notice_type = db.Column(db.String(32), nullable=False, index=True)

    # PENDING / SENT / FAILED / SKIPPED
    status = db.Column(db.String(16), nullable=False, default="PENDING", index=True)

    to_address = db.Column(db.String(200), nullable=True)
    provider_message_id = db.Column(db.String(120), nullable=True)
    error = db.Column(db.Text, nullable=True)
    payload_json = db.Column(db.Text, nullable=True)
    sent_at = db.Column(db.DateTime, nullable=True)

    # Idempotencia: un mismo aviso no se reenvía solo (salvo envío manual forzado).
    dedupe_key = db.Column(db.String(191), nullable=False, unique=True, index=True)

    trigger = db.Column(db.String(24), nullable=False, default="AUTO")  # AUTO / MANUAL / TEST
