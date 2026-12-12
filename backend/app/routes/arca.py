"""Conciliación con ARCA: importar "Mis Comprobantes" (CSV) y cruzarlo con gastos y facturas emitidas."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request

from ..acl import current_staff_user
from ..accounting_settings import fmt_pct, iva_rate_set
from ..arca_utils import (
    CREDITABLE_LETTERS,
    ArcaImportError,
    breakdown_of,
    is_invoice_voucher,
    issued_matches,
    parse_csv,
    received_matches,
    sign,
    upsert_vouchers,
    voucher_number,
)
from ..cashbox_utils import format_cuit
from ..extensions import db
from ..models.arca import ARCA_ISSUED, ARCA_RECEIVED, ArcaVoucher
from ..models.cashbox import EXPENSE_REJECTED, RECEIPT_INVOICE, Expense
from ..models.client import Client
from ..models.invoice import Invoice
from .accounting import _month_end, _month_key, _parse_month, _q, _s

bp = Blueprint("arca", __name__, url_prefix="/api/accounting/arca")

MAX_UPLOAD = 10 * 1024 * 1024
TOL_TOTAL = Decimal("0.01")
TOL_IVA = Decimal("1.00")


def _error(code: str, message: str, status: int = 400):
    return jsonify({"error": code, "message": message}), status


def _voucher_dict(v: ArcaVoucher) -> dict:
    s = sign(v)
    return {
        "id": v.id,
        "direction": v.direction,
        "date": v.voucher_date.isoformat(),
        "type_label": v.type_label,
        "letter": v.letter,
        "is_credit_note": bool(v.is_credit_note),
        "number": voucher_number(v),
        "cae": v.cae,
        "doc": v.counterparty_doc,
        "doc_formatted": format_cuit(v.counterparty_doc) if len(v.counterparty_doc or "") == 11 else v.counterparty_doc,
        "name": v.counterparty_name,
        "net": _s(Decimal(v.net_taxed) * s),
        "iva": _s(Decimal(v.iva_amount) * s),
        "total": _s(Decimal(v.total) * s),
        "breakdown": breakdown_of(v),
        "ignored": bool(v.ignored),
        "ignore_note": v.ignore_note,
    }


def _suggestion(v: ArcaVoucher) -> dict | None:
    """Detalle de IVA que ARCA informa, listo para volcar en el gasto."""
    if v.letter not in ("A", "B", "C", "M"):
        return None
    if v.letter not in CREDITABLE_LETTERS:
        return {"invoice_type": v.letter, "net_amount": None, "iva_rate": None, "iva_amount": None}
    bd = breakdown_of(v)
    rate = "21"
    if bd:
        rate = max(bd, key=lambda b: Decimal(b.get("net") or 0)).get("rate") or "21"
    return {
        "invoice_type": "A",  # las facturas M también dan crédito fiscal
        "net_amount": _s(v.net_taxed),
        "iva_rate": rate,
        "iva_amount": _s(v.iva_amount),
    }


def _received_diffs(v: ArcaVoucher, e: Expense) -> list[str]:
    diffs = []
    if abs(Decimal(e.amount) - Decimal(v.total)) > TOL_TOTAL:
        diffs.append(f"Total: gasto {_s(e.amount)} vs ARCA {_s(v.total)}")
    letter = "A" if v.letter == "M" else v.letter
    if e.invoice_type and letter and e.invoice_type != letter:
        diffs.append(f"Tipo: gasto {e.invoice_type} vs ARCA {letter}")
    elif e.invoice_type == "A" and letter == "A":
        if e.iva_amount is None or abs(Decimal(e.iva_amount) - Decimal(v.iva_amount)) > TOL_IVA:
            diffs.append(f"IVA: gasto {_s(e.iva_amount) if e.iva_amount is not None else '-'} vs ARCA {_s(v.iva_amount)}")
    return diffs


def _issued_diffs(v: ArcaVoucher, inv: Invoice) -> list[str]:
    diffs = []
    if abs(Decimal(inv.total) - Decimal(v.total)) > TOL_TOTAL:
        diffs.append(f"Total: sistema {_s(inv.total)} vs ARCA {_s(v.total)}")
    if inv.iva_amount is not None and abs(Decimal(inv.iva_amount) - Decimal(v.iva_amount)) > TOL_IVA:
        diffs.append(f"IVA: sistema {_s(inv.iva_amount)} vs ARCA {_s(v.iva_amount)}")
    if inv.cae and v.cae and inv.cae != v.cae:
        diffs.append("CAE distinto")
    if inv.status in ("VOID", "DRAFT"):
        diffs.append(f"En el sistema figura {'anulada' if inv.status == 'VOID' else 'como borrador'}")
    return diffs


# ─────────────────────────────────────────────
# Importación
# ─────────────────────────────────────────────


@bp.post("/import")
def import_csv():
    user = current_staff_user()
    direction = str(request.form.get("direction") or "").strip().upper()
    if direction not in (ARCA_RECEIVED, ARCA_ISSUED):
        return _error("invalid_direction", "Indicá si el archivo es de comprobantes recibidos o emitidos.")
    f = request.files.get("file")
    if not f or not f.filename:
        return _error("file_required", "Elegí el archivo CSV exportado de ARCA.")
    raw = f.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        return _error("file_too_large", "El archivo supera los 10 MB.")
    try:
        vouchers, errors = parse_csv(raw, direction)
    except ArcaImportError as e:
        return _error("invalid_file", str(e))
    result = upsert_vouchers(vouchers, user.id)
    result["errors"] = errors
    result["direction"] = direction
    return jsonify(result)


# ─────────────────────────────────────────────
# Conciliación del mes
# ─────────────────────────────────────────────


@bp.get("/reconcile")
def reconcile():
    first = _parse_month(request.args.get("month"))
    if first is None:
        return _error("invalid_month", "El mes debe tener el formato AAAA-MM.")
    last = _month_end(first)
    direction = str(request.args.get("direction") or ARCA_RECEIVED).strip().upper()
    if direction not in (ARCA_RECEIVED, ARCA_ISSUED):
        return _error("invalid_direction", "Dirección inválida.")

    vouchers = (
        ArcaVoucher.query.filter(
            ArcaVoucher.direction == direction,
            ArcaVoucher.voucher_date >= first,
            ArcaVoucher.voucher_date <= last,
        )
        .order_by(ArcaVoucher.voucher_date, ArcaVoucher.id)
        .all()
    )
    rows, counts = [], {"ok": 0, "diff": 0, "arca_only": 0, "ignored": 0}

    if direction == ARCA_RECEIVED:
        matches = received_matches(vouchers)
        for v in vouchers:
            d = _voucher_dict(v)
            e = matches.get(v.id)
            d["match"] = None
            d["diffs"] = []
            d["suggestion"] = None
            if v.ignored:
                d["state"] = "IGNORED"
                counts["ignored"] += 1
            elif e is None:
                d["state"] = "ARCA_ONLY"
                counts["arca_only"] += 1
            else:
                diffs = _received_diffs(v, e)
                needs_detail = e.invoice_type is None and v.letter in ("A", "B", "C", "M")
                d["match"] = {
                    "expense_id": e.id,
                    "detail": e.detail,
                    "amount": _s(e.amount),
                    "invoice_type": e.invoice_type,
                    "net_amount": _s(e.net_amount) if e.net_amount is not None else None,
                    "iva_rate": fmt_pct(Decimal(e.iva_rate)) if e.iva_rate is not None else None,
                    "iva_amount": _s(e.iva_amount) if e.iva_amount is not None else None,
                    "status": e.status,
                }
                d["diffs"] = diffs + (["El gasto no tiene detalle de IVA"] if needs_detail else [])
                d["suggestion"] = _suggestion(v)
                d["state"] = "DIFF" if d["diffs"] else "OK"
                counts["diff" if d["diffs"] else "ok"] += 1
            rows.append(d)

        # Gastos con factura del mes que no figuran en ARCA.
        exps = Expense.query.filter(
            Expense.receipt_kind == RECEIPT_INVOICE,
            Expense.status != EXPENSE_REJECTED,
            Expense.spent_at >= first,
            Expense.spent_at <= last,
        ).order_by(Expense.spent_at, Expense.id).all()
        known = set()
        if exps:
            for v in ArcaVoucher.query.filter(
                ArcaVoucher.direction == ARCA_RECEIVED,
                ArcaVoucher.counterparty_doc.in_({e.issuer_cuit for e in exps}),
            ).all():
                if is_invoice_voucher(v):
                    known.add((v.counterparty_doc, voucher_number(v)))
        missing = [
            {
                "expense_id": e.id,
                "date": e.spent_at.isoformat(),
                "number": e.invoice_number,
                "invoice_type": e.invoice_type,
                "doc_formatted": format_cuit(e.issuer_cuit),
                "detail": e.detail,
                "total": _s(e.amount),
            }
            for e in exps
            if (e.issuer_cuit, e.invoice_number) not in known
        ]
    else:
        matches = issued_matches(vouchers)
        for v in vouchers:
            d = _voucher_dict(v)
            inv = matches.get(v.id)
            d["match"] = None
            d["diffs"] = []
            d["suggestion"] = None
            if v.ignored:
                d["state"] = "IGNORED"
                counts["ignored"] += 1
            elif inv is None:
                d["state"] = "ARCA_ONLY"
                counts["arca_only"] += 1
            else:
                client = db.session.get(Client, inv.client_id)
                d["match"] = {
                    "invoice_id": inv.id,
                    "client": client.full_name if client else None,
                    "total": _s(inv.total),
                    "iva": _s(inv.iva_amount) if inv.iva_amount is not None else None,
                    "status": inv.status,
                }
                d["diffs"] = _issued_diffs(v, inv)
                d["state"] = "DIFF" if d["diffs"] else "OK"
                counts["diff" if d["diffs"] else "ok"] += 1
            rows.append(d)

        invs = (
            db.session.query(Invoice, Client)
            .join(Client, Client.id == Invoice.client_id)
            .filter(
                Invoice.is_deleted.is_(False),
                Invoice.status.in_(("ISSUED", "PAID")),
                Invoice.invoice_type.in_(("A", "B")),
                Invoice.cbte_number.isnot(None),
                Invoice.issue_date >= first,
                Invoice.issue_date <= last,
            )
            .order_by(Invoice.issue_date, Invoice.id)
            .all()
        )
        known_inv = set()
        if invs:
            for v in ArcaVoucher.query.filter(
                ArcaVoucher.direction == ARCA_ISSUED,
                ArcaVoucher.number.in_({int(i.cbte_number) for i, _ in invs}),
            ).all():
                if is_invoice_voucher(v):
                    known_inv.add((v.letter, int(v.point_of_sale), int(v.number)))
        missing = [
            {
                "invoice_id": i.id,
                "date": i.issue_date.isoformat(),
                "number": f"{int(i.point_of_sale):05d}-{int(i.cbte_number):08d}",
                "invoice_type": i.invoice_type,
                "client": c.full_name,
                "total": _s(i.total),
            }
            for i, c in invs
            if (i.invoice_type, int(i.point_of_sale), int(i.cbte_number)) not in known_inv
        ]

    return jsonify(
        {
            "month": _month_key(first),
            "direction": direction,
            "imported_count": len(vouchers),
            "counts": counts,
            "rows": rows,
            "missing": missing,
        }
    )


# ─────────────────────────────────────────────
# Acciones
# ─────────────────────────────────────────────


@bp.post("/vouchers/<int:voucher_id>/apply")
def apply_to_expense(voucher_id: int):
    """Vuelca en el gasto el detalle de ARCA (fuente de verdad): tipo, IVA y total del comprobante."""
    from .cashbox import _locking_close

    v = db.session.get(ArcaVoucher, voucher_id)
    if not v or v.direction != ARCA_RECEIVED:
        return _error("not_found", "Comprobante no encontrado.", 404)
    e = received_matches([v]).get(v.id)
    if e is None:
        return _error("no_expense", "Este comprobante no tiene un gasto cargado con el mismo CUIT y número.", 409)

    # El detalle fiscal se puede sincronizar aunque el período esté rendido: no mueve la caja.
    # El importe del gasto solo se alinea con ARCA si el período no está bloqueado.
    locked = _locking_close(e.spent_at)

    sug = _suggestion(v) or {}
    itype = str(sug.get("invoice_type") or v.letter or "").strip().upper()
    if itype == "M":
        itype = "A"
    if itype not in ("A", "B", "C"):
        return _error("invalid_invoice_type", "ARCA no informa un tipo de factura A, B o C para este comprobante.")

    net = rate = iva = None
    if itype == "A":
        try:
            net = Decimal(str(sug.get("net_amount"))).quantize(Decimal("0.01"))
            rate = Decimal(str(sug.get("iva_rate"))).quantize(Decimal("0.01"))
            iva = Decimal(str(sug.get("iva_amount"))).quantize(Decimal("0.01"))
        except (InvalidOperation, TypeError):
            return _error("invalid_iva", "ARCA no informa el detalle de IVA de este comprobante.")
        if net <= 0 or iva < 0 or rate not in iva_rate_set():
            return _error("invalid_iva", "El detalle de IVA que informa ARCA no es válido.")

    arca_total = abs(Decimal(v.total)).quantize(Decimal("0.01"))
    if arca_total <= 0:
        return _error("invalid_total", "ARCA informa un total inválido para este comprobante.")
    totals_differ = abs(Decimal(e.amount) - arca_total) > TOL_TOTAL
    amount_changed = False
    amount_skipped = False
    if totals_differ and locked is None:
        e.amount = arca_total
        amount_changed = True
    elif totals_differ and locked is not None:
        amount_skipped = True  # la rendición protege el efectivo; el IVA igual se actualiza

    e.invoice_type = itype
    e.net_amount, e.iva_rate, e.iva_amount = net, rate, iva
    if itype != "A":
        e.iva_withholding = None  # solo las facturas A llevan retención de IVA
    # Si con el total vigente ya no entran retención/percepción, se limpian.
    extras = Decimal(e.iva_withholding or 0) + Decimal(e.iibb_perception or 0)
    base = (net or Decimal(0)) + (iva or Decimal(0))
    if base + extras > Decimal(e.amount) + TOL_TOTAL:
        e.iva_withholding = None
        e.iibb_perception = None
    db.session.commit()
    note = None
    if amount_skipped and locked is not None:
        note = (
            f"Se actualizó el IVA con ARCA, pero el total del gasto quedó en {_s(e.amount)} "
            f"(ARCA informa {_s(arca_total)}) porque el período pertenece a la rendición #{locked.id}. "
            "Un administrador debe reabrirla para alinear el importe."
        )
    return jsonify(
        {
            "status": "ok",
            "expense_id": e.id,
            "amount_changed": amount_changed,
            "amount_skipped": amount_skipped,
            "amount": _s(e.amount),
            "arca_total": _s(arca_total),
            "invoice_type": e.invoice_type,
            "net_amount": _s(e.net_amount) if e.net_amount is not None else None,
            "iva_amount": _s(e.iva_amount) if e.iva_amount is not None else None,
            "message": note,
        }
    )


@bp.post("/vouchers/<int:voucher_id>/ignore")
def ignore_voucher(voucher_id: int):
    v = db.session.get(ArcaVoucher, voucher_id)
    if not v:
        return _error("not_found", "Comprobante no encontrado.", 404)
    data = request.get_json(silent=True) or {}
    v.ignored = bool(data.get("ignored", True))
    v.ignore_note = (str(data.get("note") or "").strip()[:255] or None) if v.ignored else None
    db.session.commit()
    return jsonify({"status": "ok", "ignored": v.ignored})
