"""
Conversión masiva de comprobantes X → Factura B.

- Preview síncrono (totales con IVA discriminado, agrupado por cliente).
- Ejecución por job: un job por cliente (cola TASK_WORKER).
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
from ..timezone import today_local


def _get_setting(key: str, default=None):
    s = Setting.query.get(key)
    return s.value if s else default


def _issuer() -> dict:
    return {
        "cuit": _get_setting("issuer.cuit", "30716906333"),
        "point_of_sale": int(_get_setting("issuer.point_of_sale", "2")),
    }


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
        required = invoice_type_for_iva_condition(client.iva_condition) if client else None
        ok = True
        err = None
        if required and required != "B":
            ok = False
            label = IVA_CONDITION_LABELS.get(client.iva_condition, "—") if client else "—"
            err = f"Está como {label}: corresponde Factura {required}, no B."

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


def _convert_one_client(*, client_id: int, sources: list[Invoice], issue: bool = True) -> dict[str, Any]:
    """Consolida los X de un cliente en una Factura B. Commit parcial por cliente."""
    from ..routes.invoices import _emit_invoice, _invoice_type_error

    client = db.session.get(Client, int(client_id))
    if not client:
        raise RuntimeError(f"Cliente #{client_id} no encontrado")

    type_err = _invoice_type_error("B", client)
    if type_err:
        raise RuntimeError(type_err[0].get("message") or "Tipo B no permitido")

    iva_pct = _iva_percent_default()
    net = Decimal("0")
    iva = Decimal("0")
    total = Decimal("0")
    paid = Decimal("0")
    for inv in sources:
        n, i, t = _amounts_for_invoice(inv, iva_pct)
        net += n
        iva += i
        total += t
        paid += _money(Decimal(str(inv.paid_total or 0)))
    net, iva, total, paid = _money(net), _money(iva), _money(total), _money(paid)

    issuer = _issuer()
    src_ids = [int(x.id) for x in sources]
    desc = f"Conversión de {len(sources)} comprobante(s) X: " + ", ".join(f"#{i}" for i in src_ids)
    if len(desc) > 500:
        desc = desc[:497] + "..."

    b = Invoice(
        client_id=int(client_id),
        connection_id=None,
        invoice_type="B",
        issuer_cuit=str(issuer["cuit"]),
        point_of_sale=int(issuer["point_of_sale"]),
        issue_date=today_local(),
        iva_percent=iva_pct,
        net_amount=net,
        iva_amount=iva,
        iva_condition=client.iva_condition,
        total=total,
        paid_total=paid,
        description=desc,
        notes=f"Generada desde X: {', '.join(str(i) for i in src_ids)}",
        status="DRAFT",
    )
    db.session.add(b)
    db.session.flush()

    if issue:
        err, _status = _emit_invoice(b)
        if err:
            db.session.rollback()
            raise RuntimeError(err.get("message") or err.get("error") or "Error al emitir Factura B")

    if paid >= total and total > 0 and b.status == "ISSUED":
        b.status = "PAID"

    for x in sources:
        x.converted_to_invoice_id = int(b.id)
        note = f"Convertido a Factura B #{b.id}"
        x.notes = f"{x.notes}\n{note}".strip() if x.notes else note
        x.status = "VOID"

    db.session.commit()

    slog(
        module="BILLING",
        action="CONVERT_X_TO_B",
        message=f"Cliente #{client_id}: {len(sources)} X → Factura B #{b.id}",
        details={
            "client_id": int(client_id),
            "source_ids": src_ids,
            "invoice_id": int(b.id),
            "total": str(total),
            "net_amount": str(net),
            "iva_amount": str(iva),
            "cae": b.cae,
        },
        ref_id=int(b.id),
        ref_type="invoice",
    )

    return {
        "client_id": int(client_id),
        "client_name": client.full_name,
        "invoice_id": int(b.id),
        "source_ids": src_ids,
        "total": str(total),
        "net_amount": str(net),
        "iva_amount": str(iva),
        "cae": b.cae,
        "status": b.status,
    }


def convert_batch_x_to_b(*, invoice_ids: list[int], issue: bool = True) -> dict[str, Any]:
    """
    Un lote completo: un solo job procesa todos los X seleccionados.
    Agrupa por cliente adentro; si un cliente falla, sigue con el resto.
    """
    sources, load_errors = load_source_x(invoice_ids)
    if not sources:
        raise RuntimeError(
            (load_errors[0].get("message") if load_errors else None) or "Sin comprobantes X válidos"
        )

    by_client: dict[int, list[Invoice]] = defaultdict(list)
    for x in sources:
        by_client[int(x.client_id)].append(x)

    created: list[dict] = []
    failed: list[dict] = []

    for client_id, invs in sorted(by_client.items(), key=lambda t: t[0]):
        try:
            created.append(_convert_one_client(client_id=client_id, sources=invs, issue=issue))
        except Exception as e:
            try:
                db.session.rollback()
            except Exception:
                pass
            failed.append(
                {
                    "client_id": int(client_id),
                    "invoice_ids": [int(x.id) for x in invs],
                    "error": str(e),
                }
            )
            slog(
                module="BILLING",
                action="CONVERT_X_TO_B_ERROR",
                message=f"Error convirtiendo X del cliente #{client_id}: {e}",
                level="ERROR",
                details={"client_id": int(client_id), "invoice_ids": [int(x.id) for x in invs], "error": str(e)},
                ref_id=int(client_id),
                ref_type="client",
            )

    return {
        "created": created,
        "failed": failed,
        "skipped": load_errors,
        "created_count": len(created),
        "failed_count": len(failed),
        "source_count": len(sources),
    }
