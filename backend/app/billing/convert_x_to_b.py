"""
Conversión de comprobantes X → factura fiscal (A/B).

Se convierte el mismo registro in-place: mismo id, concepto, pagos e importes.
Solo cambia el tipo (recibo X → Factura A/B) y se solicita CAE al emitir.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Any

from ..extensions import db
from ..logging_utils import slog
from ..models.client import Client
from ..models.invoice import Invoice
from ..models.setting import Setting
from ..afip.util import IVA_CONDITION_LABELS, invoice_type_for_iva_condition


def _get_setting(key: str, default=None):
    s = Setting.query.get(key)
    return s.value if s else default


def _iva_percent_default() -> Decimal:
    try:
        return Decimal(str(_get_setting("afip.iva_percent_default", "21") or "21"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("21")


def _money(v) -> Decimal:
    return Decimal(str(v if v is not None else 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def peel_iva(total: Decimal, iva_pct: Decimal) -> tuple[Decimal, Decimal]:
    """Parte un total bruto en neto + IVA."""
    total = _money(Decimal(str(total or 0)))
    iva_pct = Decimal(str(iva_pct or 0))
    if iva_pct <= 0:
        return total, Decimal("0.00")
    divisor = Decimal("1") + (iva_pct / Decimal("100"))
    net = _money(total / divisor)
    return net, _money(total - net)


def _amounts_for_invoice(inv: Invoice, iva_pct: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    total = _money(Decimal(str(inv.total or 0)))
    if inv.net_amount is not None and inv.iva_amount is not None:
        return (
            _money(Decimal(str(inv.net_amount))),
            _money(Decimal(str(inv.iva_amount))),
            total,
        )
    pct = Decimal(str(inv.iva_percent)) if inv.iva_percent is not None else iva_pct
    net, iva = peel_iva(total, pct)
    return net, iva, total


def load_source_x(invoice_ids: list[int]) -> tuple[list[Invoice], list[dict]]:
    """Carga X elegibles; devuelve (ok, errores por id)."""
    errors: list[dict] = []
    ids = sorted({int(i) for i in invoice_ids if i is not None})
    if not ids:
        return [], [{"error": "invoice_ids_required", "message": "Seleccioná al menos un comprobante X."}]

    rows = Invoice.query.filter(Invoice.id.in_(ids)).all()
    by_id = {int(x.id): x for x in rows}
    ok: list[Invoice] = []

    for iid in ids:
        x = by_id.get(iid)
        if not x or getattr(x, "is_deleted", False):
            errors.append({"invoice_id": iid, "error": "not_found", "message": f"Factura #{iid} no encontrada."})
            continue
        if (x.invoice_type or "").upper() != "X":
            errors.append({"invoice_id": iid, "error": "not_x", "message": f"#{iid} no es comprobante X."})
            continue
        if x.status not in ("ISSUED", "PAID"):
            errors.append(
                {
                    "invoice_id": iid,
                    "error": "bad_status",
                    "message": f"#{iid} debe estar emitido (estado {x.status}).",
                }
            )
            continue
        if getattr(x, "converted_to_invoice_id", None):
            errors.append(
                {
                    "invoice_id": iid,
                    "error": "already_converted",
                    "message": f"#{iid} ya fue convertido a factura #{x.converted_to_invoice_id}.",
                }
            )
            continue
        if x.cae:
            errors.append(
                {
                    "invoice_id": iid,
                    "error": "already_fiscal",
                    "message": f"#{iid} ya tiene CAE.",
                }
            )
            continue
        ok.append(x)
    return ok, errors


def preview_convert_x_to_b(invoice_ids: list[int]) -> dict[str, Any]:
    """Agrupa por cliente y calcula neto/IVA/total. No escribe en DB."""
    sources, load_errors = load_source_x(invoice_ids)
    iva_pct = _iva_percent_default()
    groups_map: dict[int, list[Invoice]] = defaultdict(list)
    for x in sources:
        groups_map[int(x.client_id)].append(x)

    groups: list[dict] = []
    for client_id, invs in sorted(groups_map.items(), key=lambda t: t[0]):
        client = db.session.get(Client, client_id)
        name = client.full_name if client else f"#{client_id}"
        target = invoice_type_for_iva_condition(client.iva_condition) if client else None
        ok = True
        err = None
        if target not in ("A", "B"):
            ok = False
            label = IVA_CONDITION_LABELS.get(client.iva_condition, "—") if client else "—"
            err = f"Condición IVA «{label}» sin tipo fiscal A/B definido."

        net = Decimal("0")
        iva = Decimal("0")
        total = Decimal("0")
        paid = Decimal("0")
        for inv in invs:
            n, i, t = _amounts_for_invoice(inv, iva_pct)
            net += n
            iva += i
            total += t
            paid += _money(Decimal(str(inv.paid_total or 0)))

        groups.append(
            {
                "client_id": client_id,
                "client_name": name,
                "invoice_ids": [int(x.id) for x in invs],
                "count": len(invs),
                "target_type": target,
                "iva_percent": str(iva_pct),
                "net_amount": str(_money(net)),
                "iva_amount": str(_money(iva)),
                "total": str(_money(total)),
                "paid_total": str(_money(paid)),
                "ok": ok,
                "error": err,
            }
        )

    ok_groups = [g for g in groups if g["ok"]]
    totals = {
        "clients": len(ok_groups),
        "count": sum(int(g["count"]) for g in ok_groups),
        "net_amount": str(_money(sum((Decimal(g["net_amount"]) for g in ok_groups), Decimal("0")))),
        "iva_amount": str(_money(sum((Decimal(g["iva_amount"]) for g in ok_groups), Decimal("0")))),
        "total": str(_money(sum((Decimal(g["total"]) for g in ok_groups), Decimal("0")))),
        "iva_percent": str(iva_pct),
    }
    return {
        "groups": groups,
        "totals": totals,
        "errors": load_errors,
        "convertible": bool(ok_groups) and not any(not g["ok"] for g in groups),
    }


def _invoice_snapshot(inv: Invoice) -> dict[str, Any]:
    return {
        "invoice_type": inv.invoice_type,
        "iva_percent": inv.iva_percent,
        "net_amount": inv.net_amount,
        "iva_amount": inv.iva_amount,
        "total": inv.total,
        "iva_condition": inv.iva_condition,
        "cbte_number": inv.cbte_number,
        "cae": inv.cae,
        "cae_due_date": inv.cae_due_date,
        "notes": inv.notes,
        "status": inv.status,
        "due_date": inv.due_date,
    }


def _restore_failed_conversion(invoice_id: int, snapshot: dict[str, Any]) -> None:
    """
    slog() y el token WSAA hacen commit a mitad de la emisión.
    Si AFIP falla, devolvemos el recibo X para poder reintentar.
    """
    try:
        db.session.rollback()
    except Exception:
        pass
    inv = db.session.get(Invoice, int(invoice_id))
    if not inv or inv.cae:
        return
    for key, value in snapshot.items():
        setattr(inv, key, value)
    db.session.commit()


def _convert_one_invoice(*, inv: Invoice, issue: bool = True) -> dict[str, Any]:
    """Pasa un X a A/B in-place (mismo id). Commit por comprobante."""
    from ..routes.invoices import _emit_invoice, _invoice_type_error

    client = db.session.get(Client, int(inv.client_id))
    if not client:
        raise RuntimeError(f"Cliente #{inv.client_id} no encontrado")

    target = invoice_type_for_iva_condition(client.iva_condition)
    if target not in ("A", "B"):
        label = IVA_CONDITION_LABELS.get(client.iva_condition, "—")
        raise RuntimeError(f"Condición IVA «{label}» sin tipo fiscal A/B definido.")

    type_err = _invoice_type_error(target, client)
    if type_err:
        raise RuntimeError(type_err[0].get("message") or f"Tipo {target} no permitido")

    iva_pct = _iva_percent_default()
    net, iva, total = _amounts_for_invoice(inv, iva_pct)
    was_paid = inv.status == "PAID"
    source_id = int(inv.id)
    snapshot = _invoice_snapshot(inv)

    inv.iva_percent = iva_pct
    inv.net_amount = net
    inv.iva_amount = iva
    inv.total = total
    inv.iva_condition = client.iva_condition

    if issue:
        # Pedimos CAE como A/B sin cambiar la letra todavía: si AFIP falla,
        # el comprobante sigue siendo X y se puede reintentar.
        err, _status = _emit_invoice(inv, invoice_type=target)
        if err:
            _restore_failed_conversion(source_id, snapshot)
            raise RuntimeError(err.get("message") or err.get("error") or f"Error al emitir Factura {target}")
        inv.invoice_type = target
        if was_paid and inv.status == "ISSUED":
            inv.status = "PAID"
    else:
        inv.invoice_type = target
        inv.cbte_number = None
        inv.cae = None
        inv.cae_due_date = None
        inv.status = "DRAFT"

    db.session.commit()

    slog(
        module="BILLING",
        action="CONVERT_X_TO_FISCAL",
        message=f"Comprobante #{source_id}: X → Factura {target} (in-place)",
        details={
            "invoice_id": source_id,
            "client_id": int(client.id),
            "target_type": target,
            "total": str(total),
            "net_amount": str(net),
            "iva_amount": str(iva),
            "cae": inv.cae,
            "status": inv.status,
        },
        ref_id=source_id,
        ref_type="invoice",
    )

    return {
        "invoice_id": source_id,
        "client_id": int(client.id),
        "client_name": client.full_name,
        "target_type": target,
        "source_ids": [source_id],
        "total": str(total),
        "net_amount": str(net),
        "iva_amount": str(iva),
        "cae": inv.cae,
        "status": inv.status,
    }


def convert_batch_x_to_b(*, invoice_ids: list[int], issue: bool = True) -> dict[str, Any]:
    """
    Convierte cada X seleccionado a factura fiscal (A/B) in-place.
    Si uno falla, sigue con el resto.
    """
    sources, load_errors = load_source_x(invoice_ids)
    if not sources:
        raise RuntimeError(
            (load_errors[0].get("message") if load_errors else None) or "Sin comprobantes X válidos"
        )

    created: list[dict] = []
    failed: list[dict] = []

    for inv in sorted(sources, key=lambda x: int(x.id)):
        try:
            # Releer por si un commit anterior dejó la sesión rara.
            fresh = db.session.get(Invoice, int(inv.id))
            if not fresh:
                raise RuntimeError(f"Factura #{inv.id} no encontrada")
            created.append(_convert_one_invoice(inv=fresh, issue=issue))
        except Exception as e:
            try:
                db.session.rollback()
            except Exception:
                pass
            failed.append(
                {
                    "invoice_id": int(inv.id),
                    "client_id": int(inv.client_id),
                    "invoice_ids": [int(inv.id)],
                    "error": str(e),
                }
            )
            slog(
                module="BILLING",
                action="CONVERT_X_TO_FISCAL_ERROR",
                message=f"Error convirtiendo X #{inv.id}: {e}",
                level="ERROR",
                details={"invoice_id": int(inv.id), "client_id": int(inv.client_id), "error": str(e)},
                ref_id=int(inv.id),
                ref_type="invoice",
            )

    return {
        "created": created,
        "failed": failed,
        "skipped": load_errors,
        "created_count": len(created),
        "failed_count": len(failed),
        "source_count": len(sources),
    }
