"""Orquestación de avisos: cola, envío, barrido diario e idempotencia."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Iterable

from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..mailer import SmtpNotConfigured, send_mail, smtp_configured
from ..models.client import Client
from ..models.invoice import Invoice
from ..models.outbound_notice import OutboundNotice
from ..models.payment import Payment
from ..timezone import today_local
from .config import NOTICE_TYPES, notifications_config, whatsapp_config
from .content import build_context
from .phone import to_whatsapp_e164
from .whatsapp import (
    WhatsAppNotConfigured,
    WhatsAppSendError,
    send_template,
    whatsapp_ready,
)

logger = logging.getLogger(__name__)

CHANNELS = ("EMAIL", "WHATSAPP")


def _flag_type_enabled(notice_type: str) -> bool:
    cfg = notifications_config()
    if not cfg.enabled:
        return False
    return bool(cfg.types.get(notice_type, True))


def _channels_for(notice_type: str, channels: Iterable[str] | None = None) -> list[str]:
    cfg = notifications_config()
    if channels:
        wanted = [c.upper() for c in channels]
    else:
        wanted = []
        if cfg.email_enabled:
            wanted.append("EMAIL")
        if cfg.whatsapp_enabled:
            wanted.append("WHATSAPP")
    out = []
    for c in wanted:
        if c not in CHANNELS:
            continue
        if c == "EMAIL" and not cfg.email_enabled and channels is None:
            continue
        if c == "WHATSAPP" and not cfg.whatsapp_enabled and channels is None:
            continue
        out.append(c)
    return out


def _dedupe_key(
    *,
    channel: str,
    notice_type: str,
    client_id: int,
    invoice_id: int | None = None,
    payment_id: int | None = None,
    reference_date: date | None = None,
    force: bool = False,
) -> str:
    parts = [channel.lower(), notice_type.lower(), f"c{int(client_id)}"]
    if invoice_id:
        parts.append(f"inv{int(invoice_id)}")
    if payment_id:
        parts.append(f"pay{int(payment_id)}")
    if reference_date:
        parts.append(reference_date.isoformat())
    if force:
        parts.append(f"m{uuid.uuid4().hex[:10]}")
    return ":".join(parts)[:191]


def _client_debt_total(client_id: int) -> Decimal:
    rows = (
        Invoice.query.filter_by(client_id=int(client_id))
        .filter(Invoice.is_deleted.is_(False))
        .filter(Invoice.status == "ISSUED")
        .all()
    )
    total = Decimal("0")
    for inv in rows:
        rem = Decimal(str(inv.total or 0)) - Decimal(str(inv.paid_total or 0))
        if rem > 0:
            total += rem
    return total


def enqueue_notice(
    *,
    client_id: int,
    notice_type: str,
    invoice_id: int | None = None,
    payment_id: int | None = None,
    channels: Iterable[str] | None = None,
    reference_date: date | None = None,
    trigger: str = "AUTO",
    force: bool = False,
    commit: bool = True,
) -> list[OutboundNotice]:
    """
    Crea filas PENDING (idempotentes) y encola jobs de envío.
    Devuelve las filas creadas (vacío si ya existían o el tipo está apagado).
    """
    notice_type = (notice_type or "").strip().upper()
    if notice_type not in NOTICE_TYPES:
        raise ValueError(f"invalid_notice_type:{notice_type}")

    if trigger != "MANUAL" and trigger != "TEST" and not _flag_type_enabled(notice_type):
        return []

    client = Client.query.get(int(client_id))
    if not client:
        raise ValueError("client_not_found")

    created: list[OutboundNotice] = []
    for channel in _channels_for(notice_type, channels):
        to_address = None
        if channel == "EMAIL":
            to_address = (client.email or "").strip() or None
            if not to_address:
                continue
        elif channel == "WHATSAPP":
            to_address = to_whatsapp_e164(client.phone)
            if not to_address:
                continue

        key = _dedupe_key(
            channel=channel,
            notice_type=notice_type,
            client_id=int(client_id),
            invoice_id=invoice_id,
            payment_id=payment_id,
            reference_date=reference_date,
            force=force or trigger == "MANUAL",
        )
        existing = OutboundNotice.query.filter_by(dedupe_key=key).first()
        if existing:
            continue

        row = OutboundNotice(
            client_id=int(client_id),
            invoice_id=int(invoice_id) if invoice_id else None,
            payment_id=int(payment_id) if payment_id else None,
            channel=channel,
            notice_type=notice_type,
            status="PENDING",
            to_address=to_address,
            dedupe_key=key,
            trigger=trigger,
        )
        try:
            with db.session.begin_nested():
                db.session.add(row)
                db.session.flush()
        except IntegrityError:
            continue
        created.append(row)

    if not created:
        if commit:
            # Nada que persistir; evitamos commits vacíos.
            pass
        return []

    if commit:
        db.session.commit()

    from ..tasks.queue import JOB_SEND_OUTBOUND_NOTICE, enqueue_job

    for row in created:
        enqueue_job(job_type=JOB_SEND_OUTBOUND_NOTICE, payload={"notice_id": int(row.id)})

    return created


def process_outbound_notice(notice_id: int) -> dict[str, Any]:
    row = OutboundNotice.query.get(int(notice_id))
    if not row:
        raise RuntimeError(f"notice_not_found:{notice_id}")
    if row.status == "SENT":
        return {"status": "already_sent", "notice_id": int(row.id)}

    client = Client.query.get(int(row.client_id))
    if not client:
        row.status = "FAILED"
        row.error = "client_not_found"
        db.session.commit()
        return {"status": "failed", "error": "client_not_found"}

    invoice = Invoice.query.get(int(row.invoice_id)) if row.invoice_id else None
    payment = Payment.query.get(int(row.payment_id)) if row.payment_id else None
    debt = _client_debt_total(int(row.client_id)) if row.notice_type == "SERVICE_CUT" else None
    ctx = build_context(
        client=client,
        notice_type=row.notice_type,
        invoice=invoice,
        payment=payment,
        debt_total=debt,
    )

    try:
        if row.channel == "EMAIL":
            result = _send_email(row, ctx)
        elif row.channel == "WHATSAPP":
            result = _send_whatsapp(row, ctx)
        else:
            raise RuntimeError(f"unknown_channel:{row.channel}")
    except (SmtpNotConfigured, WhatsAppNotConfigured) as e:
        row.status = "SKIPPED"
        row.error = str(e)
        db.session.commit()
        return {"status": "skipped", "error": str(e)}
    except WhatsAppSendError as e:
        row.status = "FAILED"
        row.error = str(e)
        row.payload_json = json.dumps({"error_payload": e.payload}, ensure_ascii=False, default=str)[:4000]
        db.session.commit()
        raise
    except Exception as e:
        row.status = "FAILED"
        row.error = str(e)
        db.session.commit()
        raise

    row.status = "SENT"
    row.sent_at = datetime.utcnow()
    row.error = None
    row.provider_message_id = (result.get("message_id") or None)
    row.payload_json = json.dumps(result, ensure_ascii=False, default=str)[:4000]
    db.session.commit()
    return {"status": "sent", "notice_id": int(row.id), "channel": row.channel, **result}


def _send_email(row: OutboundNotice, ctx: dict[str, Any]) -> dict[str, Any]:
    if not smtp_configured():
        raise SmtpNotConfigured("smtp_not_configured")
    to = (row.to_address or "").strip()
    if not to:
        raise RuntimeError("no_email")

    issuer = ctx["issuer_name"]
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
      <h2 style="color: #1a1a2e;">{issuer}</h2>
      <p>{ctx["email_html"]}</p>
      <p style="color: #999; font-size: 12px;">Este es un mensaje automático generado por {issuer}.</p>
    </div>
    """
    send_mail(to=to, subject=ctx["subject"], html=html)
    return {"ok": True, "to": to, "subject": ctx["subject"], "message_id": None}


def _send_whatsapp(row: OutboundNotice, ctx: dict[str, Any]) -> dict[str, Any]:
    cfg = whatsapp_config()
    if not whatsapp_ready(cfg):
        raise WhatsAppNotConfigured("whatsapp_not_configured")
    template = cfg.templates.get(row.notice_type) or row.notice_type.lower()
    return send_template(
        to_phone=row.to_address or "",
        template_name=template,
        body_params=list(ctx.get("wa_body_params") or []),
        cfg=cfg,
    )


def _unpaid_issued_invoices():
    return (
        Invoice.query.filter(Invoice.is_deleted.is_(False))
        .filter(Invoice.status == "ISSUED")
        .filter(Invoice.due_date.isnot(None))
        .filter(Invoice.paid_total < Invoice.total)
    )


def queue_due_notices(*, today: date | None = None) -> dict[str, Any]:
    """
    Barrido diario:
      - facturas emitidas hoy → INVOICE_ISSUED
      - vencen en N días → DUE_SOON
      - vencidas hace M días → OVERDUE
    """
    cfg = notifications_config()
    if not cfg.enabled:
        return {"skipped": "notifications_disabled", "queued": 0}

    day = today or today_local()
    queued = 0
    counts = {"INVOICE_ISSUED": 0, "DUE_SOON": 0, "OVERDUE": 0}

    if cfg.types.get("INVOICE_ISSUED", True):
        issued_today = (
            Invoice.query.filter(Invoice.is_deleted.is_(False))
            .filter(Invoice.status == "ISSUED")
            .filter(Invoice.issue_date == day)
            .all()
        )
        for inv in issued_today:
            rows = enqueue_notice(
                client_id=int(inv.client_id),
                notice_type="INVOICE_ISSUED",
                invoice_id=int(inv.id),
                reference_date=day,
                trigger="AUTO",
                commit=True,
            )
            counts["INVOICE_ISSUED"] += len(rows)
            queued += len(rows)

    if cfg.types.get("DUE_SOON", True) and cfg.due_soon_days >= 0:
        target = day + timedelta(days=cfg.due_soon_days)
        for inv in _unpaid_issued_invoices().filter(Invoice.due_date == target).all():
            rows = enqueue_notice(
                client_id=int(inv.client_id),
                notice_type="DUE_SOON",
                invoice_id=int(inv.id),
                reference_date=target,
                trigger="AUTO",
                commit=True,
            )
            counts["DUE_SOON"] += len(rows)
            queued += len(rows)

    if cfg.types.get("OVERDUE", True) and cfg.overdue_after_days >= 0:
        target = day - timedelta(days=cfg.overdue_after_days)
        for inv in _unpaid_issued_invoices().filter(Invoice.due_date == target).all():
            rows = enqueue_notice(
                client_id=int(inv.client_id),
                notice_type="OVERDUE",
                invoice_id=int(inv.id),
                reference_date=target,
                trigger="AUTO",
                commit=True,
            )
            counts["OVERDUE"] += len(rows)
            queued += len(rows)

    logger.info("Notifications sweep %s: queued=%d %s", day.isoformat(), queued, counts)
    return {"date": day.isoformat(), "queued": queued, "by_type": counts}


def enqueue_invoice_issued(invoice: Invoice, *, trigger: str = "AUTO") -> list[OutboundNotice]:
    if not invoice or not invoice.client_id or invoice.status != "ISSUED":
        return []
    return enqueue_notice(
        client_id=int(invoice.client_id),
        notice_type="INVOICE_ISSUED",
        invoice_id=int(invoice.id),
        reference_date=invoice.issue_date or today_local(),
        trigger=trigger,
        commit=True,
    )


def enqueue_payment_received(
    *,
    client_id: int,
    payment_id: int,
    invoice_id: int | None = None,
    trigger: str = "AUTO",
) -> list[OutboundNotice]:
    return enqueue_notice(
        client_id=int(client_id),
        notice_type="PAYMENT_RECEIVED",
        payment_id=int(payment_id),
        invoice_id=int(invoice_id) if invoice_id else None,
        reference_date=today_local(),
        trigger=trigger,
        commit=True,
    )


def enqueue_service_cut(*, client_id: int, trigger: str = "AUTO") -> list[OutboundNotice]:
    return enqueue_notice(
        client_id=int(client_id),
        notice_type="SERVICE_CUT",
        reference_date=today_local(),
        trigger=trigger,
        commit=True,
    )


def notice_to_dict(row: OutboundNotice) -> dict[str, Any]:
    return {
        "id": int(row.id),
        "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
        "sent_at": row.sent_at.isoformat() + "Z" if row.sent_at else None,
        "client_id": int(row.client_id),
        "invoice_id": int(row.invoice_id) if row.invoice_id else None,
        "payment_id": int(row.payment_id) if row.payment_id else None,
        "channel": row.channel,
        "notice_type": row.notice_type,
        "status": row.status,
        "to_address": row.to_address,
        "provider_message_id": row.provider_message_id,
        "error": row.error,
        "trigger": row.trigger,
        "dedupe_key": row.dedupe_key,
    }
