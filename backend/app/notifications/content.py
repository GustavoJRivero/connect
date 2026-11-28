"""Textos y parámetros de plantilla para cada tipo de aviso."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..models.client import Client
from ..models.invoice import Invoice
from ..models.payment import Payment
from ..models.setting import Setting


def _issuer_name() -> str:
    s = Setting.query.get("issuer.name")
    name = str(s.value).strip() if s is not None and s.value is not None else ""
    return name or "Connect"


def _money(value: Any) -> str:
    try:
        return f"{Decimal(str(value)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return str(value)


def _date(d) -> str:
    if not d:
        return "—"
    try:
        return d.strftime("%d/%m/%Y")
    except Exception:
        return str(d)


def _greeting_name(client: Client) -> str:
    """Nombre corto para WhatsApp: primer nombre en personas, razón social en empresas."""
    full = (client.full_name or "cliente").strip()
    if (client.kind or "").upper() == "COMPANY":
        return full
    return full.split()[0] if full else "cliente"


def invoice_label(invoice: Invoice | None) -> str:
    if not invoice:
        return "—"
    pv = str(invoice.point_of_sale or 0).zfill(5)
    num = str(invoice.cbte_number or invoice.id).zfill(8)
    return f"{invoice.invoice_type} {pv}-{num}"


def build_context(
    *,
    client: Client,
    notice_type: str,
    invoice: Invoice | None = None,
    payment: Payment | None = None,
    debt_total: Decimal | None = None,
) -> dict[str, Any]:
    """Datos usados por email y por variables de plantilla de WhatsApp."""
    full_name = (client.full_name or "cliente").strip()
    greet = _greeting_name(client)
    issuer = _issuer_name()
    amount = None
    due = None
    inv_label = None

    if invoice is not None:
        remaining = Decimal(str(invoice.total or 0)) - Decimal(str(invoice.paid_total or 0))
        amount = remaining if remaining > 0 else Decimal(str(invoice.total or 0))
        due = invoice.due_date
        inv_label = invoice_label(invoice)
    elif payment is not None:
        amount = Decimal(str(payment.amount or 0))
    elif debt_total is not None:
        amount = Decimal(str(debt_total))

    amount_str = _money(amount if amount is not None else Decimal("0"))
    due_str = _date(due)
    inv_str = inv_label or "—"

    subjects = {
        "INVOICE_ISSUED": f"{issuer} — Factura {inv_str} disponible",
        "DUE_SOON": f"{issuer} — Recordatorio: vence el {due_str}",
        "OVERDUE": f"{issuer} — Factura {inv_str} pendiente",
        "SERVICE_CUT": f"{issuer} — Servicio suspendido",
        "PAYMENT_RECEIVED": f"{issuer} — Pago acreditado",
    }

    email_bodies = {
        "INVOICE_ISSUED": (
            f"Hola <b>{full_name}</b>,<br><br>"
            f"Ya está disponible tu factura <b>{inv_str}</b> del servicio de internet "
            f"por <b>${amount_str}</b>. El vencimiento es el <b>{due_str}</b>.<br><br>"
            f"Si ya la abonaste, no tenés que hacer nada.<br><br>"
            f"Podés consultar el detalle y pagar desde el portal de clientes."
        ),
        "DUE_SOON": (
            f"Hola <b>{full_name}</b>,<br><br>"
            f"Te recordamos que la factura <b>{inv_str}</b> por <b>${amount_str}</b> "
            f"vence el <b>{due_str}</b>.<br><br>"
            f"Podés abonarla desde el portal de clientes. "
            f"Si ya la pagaste, ignorá este mensaje."
        ),
        "OVERDUE": (
            f"Hola <b>{full_name}</b>,<br><br>"
            f"La factura <b>{inv_str}</b> por <b>${amount_str}</b> figura vencida "
            f"desde el <b>{due_str}</b>.<br><br>"
            f"Según las condiciones del servicio, la cuenta puede suspenderse si el pago "
            f"sigue pendiente. Podés regularizarla desde el portal de clientes."
        ),
        "SERVICE_CUT": (
            f"Hola <b>{full_name}</b>,<br><br>"
            f"Tu servicio de internet quedó suspendido por falta de pago. "
            f"El saldo pendiente es <b>${amount_str}</b>.<br><br>"
            f"Cuando se acredite el pago, la reconexión se procesa en forma automática."
        ),
        "PAYMENT_RECEIVED": (
            f"Hola <b>{full_name}</b>,<br><br>"
            f"Registramos tu pago de <b>${amount_str}</b>. Gracias.<br><br>"
            f"Si el servicio estaba suspendido, la reconexión puede demorar unos minutos."
        ),
    }

    # Orden exacto de {{1}}…{{n}} según templates.py
    wa_params = {
        "INVOICE_ISSUED": [greet, inv_str, amount_str, due_str],
        "DUE_SOON": [greet, inv_str, amount_str, due_str],
        "OVERDUE": [greet, inv_str, amount_str, due_str],
        "SERVICE_CUT": [greet, amount_str],
        "PAYMENT_RECEIVED": [greet, amount_str],
    }

    return {
        "client_name": full_name,
        "greeting_name": greet,
        "issuer_name": issuer,
        "amount": amount_str,
        "due_date": due_str,
        "invoice_label": inv_label,
        "subject": subjects.get(notice_type, f"{issuer} — Aviso"),
        "email_html": email_bodies.get(notice_type, f"Hola {full_name}, tenés un aviso de {issuer}."),
        "wa_body_params": wa_params.get(notice_type, [greet]),
    }
