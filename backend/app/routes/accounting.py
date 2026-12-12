"""Contabilidad: libro de IVA mensual (ventas y compras) y saldo de IVA.

- IVA ventas (débito fiscal): facturas A/B emitidas (ISSUED/PAID, no borradas) con fecha de emisión en el mes.
  Usa el desglose congelado al emitir; en facturas viejas sin desglose lo estima con la alícuota por defecto.
- IVA compras (crédito fiscal): gastos aprobados con factura **A** (los de tipo B/C no dan crédito fiscal).
  Las facturas cargadas antes de pedir el detalle de IVA quedan marcadas como "sin detalle".
- Retenciones/percepciones de IVA sufridas (campo del gasto, solo facturas A): pago a cuenta, restan del saldo.
- IIBB (Chaco): alícuota × neto gravado de ventas + adicional sobre ese impuesto (parámetros editables);
  las percepciones de IIBB sufridas (campo del gasto) se descuentan como pago a cuenta; un saldo a favor se arrastra al mes siguiente (ajustable a mano).
- Saldo: débito − crédito − retenciones. Un saldo a favor se arrastra al mes siguiente (saldo técnico); uno a pagar se
  asume presentado y pagado. Se puede fijar a mano el saldo a favor que entra a un mes (saldo inicial).
"""
from __future__ import annotations

import calendar
import csv
import io
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal

from flask import Blueprint, Response, jsonify, request
from sqlalchemy import func

from ..accounting_settings import (
    DEFAULT_IIBB_RATE,
    DEFAULT_IIBB_SURCHARGE,
    DEFAULT_IVA_RATES,
    MAX_IVA_RATES,
    fmt_pct,
    iibb_config,
    iva_rates,
    parse_percent,
    save_config,
)
from ..arca_utils import CREDITABLE_LETTERS, breakdown_of, sign, unmatched_vouchers, voucher_number
from ..extensions import db
from ..models.arca import ARCA_ISSUED, ARCA_RECEIVED
from ..models.cashbox import EXPENSE_APPROVED, RECEIPT_INVOICE, Expense
from ..models.client import Client
from ..models.invoice import Invoice
from ..models.setting import Setting
from ..timezone import today_local

bp = Blueprint("accounting", __name__, url_prefix="/api/accounting")

ZERO = Decimal("0.00")
SALES_STATUSES = ("ISSUED", "PAID")
FISCAL_TYPES = ("A", "B")
MAX_WINDOW = 36


def _q(v) -> Decimal:
    return Decimal(v or 0).quantize(Decimal("0.01"))


def _s(v) -> str:
    return str(_q(v))


def _error(code: str, message: str, status: int = 400):
    return jsonify({"error": code, "message": message}), status


def _parse_month(raw: str | None) -> date | None:
    """'YYYY-MM' → primer día del mes. Sin valor: mes actual."""
    if not raw:
        t = today_local()
        return date(t.year, t.month, 1)
    try:
        y, m = str(raw).split("-")
        return date(int(y), int(m), 1)
    except (ValueError, TypeError):
        return None


def _month_end(first: date) -> date:
    return date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])


def _add_months(first: date, n: int) -> date:
    idx = first.year * 12 + (first.month - 1) + n
    return date(idx // 12, idx % 12 + 1, 1)


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _default_iva_rate() -> Decimal:
    row = db.session.get(Setting, "afip.iva_percent_default")
    try:
        return Decimal(str((row.value if row else None) or "21").strip())
    except Exception:
        return Decimal("21")


def _invoice_number(pos, num) -> str:
    return f"{int(pos or 0):05d}-{int(num or 0):08d}"


def _rate_of(breakdown: list[dict]) -> str:
    """Alícuota de un comprobante de ARCA: la única, o "mixto" si tiene varias."""
    rates = {b.get("rate") for b in breakdown if Decimal(b.get("net") or 0) != 0 or Decimal(b.get("iva") or 0) != 0}
    if len(rates) == 1:
        return rates.pop()
    return "mixto" if rates else ""


def _fmt_rate(r) -> str:
    return fmt_pct(Decimal(r)) if r is not None else ""


# ─────────────────────────────────────────────
# Detalle del mes
# ─────────────────────────────────────────────


def _sales_rows(first: date) -> list[dict]:
    last = _month_end(first)
    default_rate = _default_iva_rate()
    q = (
        db.session.query(Invoice, Client)
        .join(Client, Client.id == Invoice.client_id)
        .filter(
            Invoice.is_deleted.is_(False),
            Invoice.status.in_(SALES_STATUSES),
            Invoice.invoice_type.in_(FISCAL_TYPES),
            Invoice.issue_date >= first,
            Invoice.issue_date <= last,
        )
        .order_by(Invoice.issue_date, Invoice.invoice_type, Invoice.cbte_number, Invoice.id)
    )
    rows = []
    for inv, c in q.all():
        total = _q(inv.total)
        estimated = inv.iva_amount is None or inv.net_amount is None
        if estimated:
            rate = Decimal(inv.iva_percent) if inv.iva_percent is not None else default_rate
            net = (total / (Decimal(1) + rate / Decimal(100))).quantize(Decimal("0.01"))
            iva = total - net
        else:
            rate = Decimal(inv.iva_percent) if inv.iva_percent is not None else default_rate
            net, iva = _q(inv.net_amount), _q(inv.iva_amount)
        rows.append(
            {
                "id": inv.id,
                "date": inv.issue_date.isoformat(),
                "type": inv.invoice_type,
                "number": _invoice_number(inv.point_of_sale, inv.cbte_number),
                "counterparty": c.full_name,
                "doc": c.cuit or c.dni or "",
                "rate": _fmt_rate(rate),
                "net": _s(net),
                "iva": _s(iva),
                "total": _s(total),
                "estimated": bool(estimated),
                "source": "SISTEMA",
            }
        )
    # Comprobantes emitidos que figuran en ARCA pero no en el sistema: también son débito fiscal.
    for v in unmatched_vouchers(ARCA_ISSUED, first, last):
        s = sign(v)
        bd = breakdown_of(v)
        rows.append(
            {
                "id": f"arca-{v.id}",
                "date": v.voucher_date.isoformat(),
                "type": v.letter or "",
                "number": voucher_number(v),
                "counterparty": v.counterparty_name or "",
                "doc": v.counterparty_doc or "",
                "rate": _rate_of(bd),
                "net": _s(Decimal(v.net_taxed) * s),
                "iva": _s(Decimal(v.iva_amount) * s),
                "total": _s(Decimal(v.total) * s),
                "estimated": False,
                "source": "ARCA",
                "breakdown": [{"rate": b["rate"], "net": _s(Decimal(b["net"]) * s), "iva": _s(Decimal(b["iva"]) * s)} for b in bd],
            }
        )
    rows.sort(key=lambda r: (r["date"], r["number"]))
    return rows


def _purchase_rows(first: date) -> list[dict]:
    last = _month_end(first)
    q = (
        Expense.query.filter(
            Expense.receipt_kind == RECEIPT_INVOICE,
            Expense.status == EXPENSE_APPROVED,
            Expense.spent_at >= first,
            Expense.spent_at <= last,
        )
        .order_by(Expense.spent_at, Expense.id)
        .all()
    )
    rows = []
    for e in q:
        total = _q(e.amount)
        credit = e.invoice_type == "A" and e.iva_amount is not None
        rows.append(
            {
                "id": e.id,
                "date": e.spent_at.isoformat(),
                "type": e.invoice_type or "",
                "number": e.invoice_number or "",
                "counterparty": e.detail,
                "doc": e.issuer_cuit or "",
                "rate": _fmt_rate(e.iva_rate) if credit else "",
                "net": _s(e.net_amount) if credit else None,
                "iva": _s(e.iva_amount) if credit else None,
                "withholding": _s(e.iva_withholding) if e.iva_withholding else None,
                "iibb_perception": _s(e.iibb_perception) if e.iibb_perception else None,
                "total": _s(total),
                # B/C no dan crédito fiscal; sin tipo = cargada antes de pedir el detalle de IVA.
                "credit": bool(credit),
                "missing_detail": e.invoice_type is None,
                "source": "SISTEMA",
            }
        )
    # Facturas recibidas que figuran en ARCA pero no se cargaron como gasto: suman al libro igual.
    for v in unmatched_vouchers(ARCA_RECEIVED, first, last):
        s = sign(v)
        bd = breakdown_of(v)
        credit = v.letter in CREDITABLE_LETTERS and Decimal(v.iva_amount) != 0
        rows.append(
            {
                "id": f"arca-{v.id}",
                "date": v.voucher_date.isoformat(),
                "type": v.letter or "",
                "number": voucher_number(v),
                "counterparty": v.counterparty_name or "",
                "doc": v.counterparty_doc or "",
                "rate": _rate_of(bd) if credit else "",
                "net": _s(Decimal(v.net_taxed) * s) if credit else None,
                "iva": _s(Decimal(v.iva_amount) * s) if credit else None,
                "withholding": None,
                "iibb_perception": None,
                "total": _s(Decimal(v.total) * s),
                "credit": bool(credit),
                "missing_detail": False,
                "source": "ARCA",
                "breakdown": [{"rate": b["rate"], "net": _s(Decimal(b["net"]) * s), "iva": _s(Decimal(b["iva"]) * s)} for b in bd] if credit else [],
            }
        )
    rows.sort(key=lambda r: (r["date"], r["number"]))
    return rows


def _totals(rows: list[dict], iva_key: str = "iva") -> dict:
    by_rate: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"net": ZERO, "iva": ZERO})
    net = iva = total = ZERO
    for r in rows:
        total += Decimal(r["total"])
        if r.get(iva_key) is None:
            continue
        net += Decimal(r["net"])
        iva += Decimal(r[iva_key])
        for b in r.get("breakdown") or [{"rate": r["rate"], "net": r["net"], "iva": r[iva_key]}]:
            by_rate[b["rate"]]["net"] += Decimal(b["net"])
            by_rate[b["rate"]]["iva"] += Decimal(b["iva"])
    return {
        "net": _s(net),
        "iva": _s(iva),
        "total": _s(total),
        "count": len(rows),
        "by_rate": [
            {"rate": k, "net": _s(v["net"]), "iva": _s(v["iva"])}
            for k, v in sorted(by_rate.items(), key=lambda kv: Decimal(kv[0] or 0))
        ],
    }


@bp.get("/vat")
def vat_month():
    first = _parse_month(request.args.get("month"))
    if first is None:
        return _error("invalid_month", "El mes debe tener el formato AAAA-MM.")
    sales = _sales_rows(first)
    purchases = _purchase_rows(first)
    s_tot = _totals(sales)
    p_tot = _totals(purchases)
    p_tot["withholding"] = _s(sum((Decimal(r["withholding"]) for r in purchases if r.get("withholding")), ZERO))
    p_tot["iibb_perception"] = _s(
        sum((Decimal(r["iibb_perception"]) for r in purchases if r.get("iibb_perception")), ZERO)
    )
    p_tot["no_credit_total"] = _s(sum((Decimal(r["total"]) for r in purchases if not r["credit"]), ZERO))
    p_tot["missing_detail_count"] = sum(1 for r in purchases if r["missing_detail"])
    s_tot["estimated_count"] = sum(1 for r in sales if r["estimated"])
    return jsonify(
        {
            "month": _month_key(first),
            "from": first.isoformat(),
            "to": _month_end(first).isoformat(),
            "sales": {"rows": sales, "totals": s_tot},
            "purchases": {"rows": purchases, "totals": p_tot},
            "balance": _s(Decimal(s_tot["iva"]) - Decimal(p_tot["iva"]) - Decimal(p_tot["withholding"])),
        }
    )


# ─────────────────────────────────────────────
# Saldo mensual con arrastre
# ─────────────────────────────────────────────


def _sales_by_month(first: date, last: date) -> dict[str, dict[str, Decimal]]:
    """Neto gravado e IVA (débito fiscal) de ventas por mes: facturas del sistema + comprobantes de ARCA sin cruzar."""
    out: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"net": ZERO, "iva": ZERO})
    base = [
        Invoice.is_deleted.is_(False),
        Invoice.status.in_(SALES_STATUSES),
        Invoice.invoice_type.in_(FISCAL_TYPES),
        Invoice.issue_date >= first,
        Invoice.issue_date <= last,
    ]
    ym = func.date_format(Invoice.issue_date, "%Y-%m")
    for key, net, iva in (
        db.session.query(
            ym, func.coalesce(func.sum(Invoice.net_amount), 0), func.coalesce(func.sum(Invoice.iva_amount), 0)
        )
        .filter(*base, Invoice.iva_amount.isnot(None), Invoice.net_amount.isnot(None))
        .group_by(ym)
        .all()
    ):
        out[key]["net"] += Decimal(net or 0)
        out[key]["iva"] += Decimal(iva or 0)
    # Facturas viejas sin desglose: se estima con su alícuota (o la por defecto).
    default_rate = _default_iva_rate()
    for issue_date, total, rate in (
        db.session.query(Invoice.issue_date, Invoice.total, Invoice.iva_percent)
        .filter(*base)
        .filter((Invoice.iva_amount.is_(None)) | (Invoice.net_amount.is_(None)))
        .all()
    ):
        r = Decimal(rate) if rate is not None else default_rate
        t = _q(total)
        net = (t / (Decimal(1) + r / Decimal(100))).quantize(Decimal("0.01"))
        key = _month_key(issue_date)
        out[key]["net"] += net
        out[key]["iva"] += t - net
    for v in unmatched_vouchers(ARCA_ISSUED, first, last):
        key = _month_key(v.voucher_date)
        out[key]["net"] += Decimal(v.net_taxed) * sign(v)
        out[key]["iva"] += Decimal(v.iva_amount) * sign(v)
    return out


def _debit_by_month(first: date, last: date) -> dict[str, Decimal]:
    return {k: v["iva"] for k, v in _sales_by_month(first, last).items()}

def _credit_by_month(first: date, last: date) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    ym = func.date_format(Expense.spent_at, "%Y-%m")
    for key, total in (
        db.session.query(ym, func.coalesce(func.sum(Expense.iva_amount), 0))
        .filter(
            Expense.receipt_kind == RECEIPT_INVOICE,
            Expense.status == EXPENSE_APPROVED,
            Expense.invoice_type == "A",
            Expense.iva_amount.isnot(None),
            Expense.spent_at >= first,
            Expense.spent_at <= last,
        )
        .group_by(ym)
        .all()
    ):
        out[key] += Decimal(total or 0)
    for v in unmatched_vouchers(ARCA_RECEIVED, first, last):
        if v.letter in CREDITABLE_LETTERS:
            out[_month_key(v.voucher_date)] += Decimal(v.iva_amount) * sign(v)
    return out


def _withholding_by_month(first: date, last: date) -> dict[str, Decimal]:
    """Retenciones/percepciones de IVA sufridas (pagos a cuenta) de gastos aprobados."""
    out: dict[str, Decimal] = defaultdict(Decimal)
    ym = func.date_format(Expense.spent_at, "%Y-%m")
    for key, total in (
        db.session.query(ym, func.coalesce(func.sum(Expense.iva_withholding), 0))
        .filter(
            Expense.receipt_kind == RECEIPT_INVOICE,
            Expense.status == EXPENSE_APPROVED,
            Expense.iva_withholding.isnot(None),
            Expense.spent_at >= first,
            Expense.spent_at <= last,
        )
        .group_by(ym)
        .all()
    ):
        out[key] += Decimal(total or 0)
    return out


CARRY_KEY = "accounting.vat_carry"
IIBB_CARRY_KEY = "accounting.iibb_carry"
MAX_BACK = 60  # meses hacia atrás que se recalculan para llegar a un saldo inicial viejo


def _load_carry(key: str = CARRY_KEY) -> dict[str, dict]:
    """Saldos a favor cargados a mano: {"AAAA-MM": {"amount": "1234.00", "note": "..."}}."""
    row = db.session.get(Setting, key)
    try:
        data = json.loads((row.value if row else None) or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _save_carry(data: dict, key: str = CARRY_KEY) -> None:
    row = db.session.get(Setting, key)
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    if row:
        row.value = payload
    else:
        db.session.add(Setting(key=key, value=payload))
    db.session.commit()


def _set_manual_carry(setting_key: str):
    data = request.get_json(silent=True) or {}
    first = _parse_month(data.get("month"))
    if first is None or not data.get("month"):
        return _error("invalid_month", "El mes debe tener el formato AAAA-MM.")
    try:
        amount = Decimal(str(data.get("amount")).strip().replace(",", ".")).quantize(Decimal("0.01"))
    except Exception:
        return _error("invalid_amount", "Ingresá un monto válido (0 o más).")
    if not amount.is_finite() or amount < 0 or amount > Decimal("99999999.99"):
        return _error("invalid_amount", "Ingresá un monto válido (0 o más).")
    note = str(data.get("note") or "").strip()[:200]
    cfg = _load_carry(setting_key)
    cfg[_month_key(first)] = {"amount": str(amount), "note": note}
    _save_carry(cfg, setting_key)
    return jsonify({"status": "ok", "month": _month_key(first)})


def _clear_manual_carry(setting_key: str):
    first = _parse_month(request.args.get("month"))
    if first is None or not request.args.get("month"):
        return _error("invalid_month", "El mes debe tener el formato AAAA-MM.")
    cfg = _load_carry(setting_key)
    cfg.pop(_month_key(first), None)
    _save_carry(cfg, setting_key)
    return jsonify({"status": "ok"})


@bp.get("/vat/summary")
def vat_summary():
    """Débito, crédito y saldo de los últimos N meses (hasta `to`, por defecto el mes actual).

    Un saldo inicial cargado a mano para un mes reemplaza al arrastre calculado: así no hace falta
    cargar todo el historial previo.
    """
    end_first = _parse_month(request.args.get("to"))
    if end_first is None:
        return _error("invalid_month", "El mes debe tener el formato AAAA-MM.")
    months = max(1, min(request.args.get("months", 12, type=int) or 12, MAX_WINDOW))
    start_first = _add_months(end_first, -(months - 1))
    last = _month_end(end_first)

    carry_cfg = _load_carry()
    # Si hay un saldo inicial anterior a la ventana, se calcula desde ahí para llegar al arrastre correcto.
    calc_first = start_first
    opening_keys = sorted(k for k in carry_cfg if _parse_month(k) is not None)
    if opening_keys:
        earliest = _parse_month(opening_keys[0])
        floor = _add_months(end_first, -MAX_BACK)
        if earliest < calc_first:
            calc_first = max(earliest, floor)
    total_months = (end_first.year - calc_first.year) * 12 + end_first.month - calc_first.month + 1

    debit = _debit_by_month(calc_first, last)
    credit = _credit_by_month(calc_first, last)
    withheld = _withholding_by_month(calc_first, last)

    items = []
    carry = ZERO  # saldo técnico a favor que viene del mes anterior
    for i in range(total_months):
        m = _add_months(calc_first, i)
        key = _month_key(m)
        manual = carry_cfg.get(key)
        if manual is not None:
            try:
                carry = _q(Decimal(str(manual.get("amount", 0))))
            except Exception:
                pass
        d, c, w = _q(debit.get(key)), _q(credit.get(key)), _q(withheld.get(key))
        net = d - c - w - carry
        if net < 0:
            payable, carry_out = ZERO, -net
        else:
            payable, carry_out = net, ZERO
        items.append(
            {
                "month": key,
                "debit": _s(d),
                "credit": _s(c),
                "withholding": _s(w),
                "carry_in": _s(carry),
                "carry_manual": manual is not None,
                "carry_note": (manual or {}).get("note") or None,
                "before_opening": bool(opening_keys) and key < opening_keys[0],
                "payable": _s(payable),
                "in_favor": _s(carry_out),
            }
        )
        carry = carry_out
    items = [it for it in items if it["month"] >= _month_key(start_first)]
    return jsonify({"items": items, "from": _month_key(start_first), "to": _month_key(end_first)})


@bp.put("/vat/carry")
def set_carry():
    """Fija el saldo a favor de IVA que se arrastra a un mes (saldo inicial o corrección). Requiere editar."""
    return _set_manual_carry(CARRY_KEY)


@bp.delete("/vat/carry")
def clear_carry():
    return _clear_manual_carry(CARRY_KEY)

# ─────────────────────────────────────────────
# Parámetros (alícuotas de IVA e IIBB)
# ─────────────────────────────────────────────


def _config_payload() -> dict:
    iibb = iibb_config()
    return {
        "iva_rates": iva_rates(),
        "iibb": {
            "jurisdiction": "Chaco",
            "enabled": iibb["enabled"],
            "rate": fmt_pct(iibb["rate"]),
            "surcharge": fmt_pct(iibb["surcharge"]),
        },
        "defaults": {
            "iva_rates": DEFAULT_IVA_RATES,
            "iibb_rate": str(DEFAULT_IIBB_RATE),
            "iibb_surcharge": str(DEFAULT_IIBB_SURCHARGE),
        },
    }


@bp.get("/config")
def get_config():
    return jsonify(_config_payload())


@bp.put("/config")
def update_config():
    """Alícuotas de IVA habilitadas y parámetros de IIBB. Requiere permiso de edición."""
    data = request.get_json(silent=True) or {}
    current = iibb_config()

    raw_rates = data.get("iva_rates")
    if raw_rates is None:
        rates = [Decimal(r) for r in iva_rates()]
    else:
        if not isinstance(raw_rates, list) or not raw_rates or len(raw_rates) > MAX_IVA_RATES:
            return _error("invalid_iva_rates", f"Indicá entre 1 y {MAX_IVA_RATES} alícuotas de IVA.")
        rates = []
        for raw in raw_rates:
            d = parse_percent(raw)
            if d is None:
                return _error("invalid_iva_rates", f"La alícuota «{raw}» no es válida (0 a 100).")
            rates.append(d)

    iibb_in = data.get("iibb") if isinstance(data.get("iibb"), dict) else {}
    rate = current["rate"] if "rate" not in iibb_in else parse_percent(iibb_in.get("rate"))
    surcharge = current["surcharge"] if "surcharge" not in iibb_in else parse_percent(iibb_in.get("surcharge"))
    if rate is None:
        return _error("invalid_iibb_rate", "La alícuota de IIBB no es válida (0 a 100).")
    if surcharge is None:
        return _error("invalid_iibb_surcharge", "El adicional de IIBB no es válido (0 a 100).")
    enabled = current["enabled"] if "enabled" not in iibb_in else bool(iibb_in.get("enabled"))

    save_config(rates=rates, iibb_enabled=enabled, iibb_rate=rate, iibb_surcharge=surcharge)
    return jsonify(_config_payload())


# ─────────────────────────────────────────────
# Ingresos Brutos (IIBB Chaco)
# ─────────────────────────────────────────────


def _iibb_perception_by_month(first: date, last: date) -> dict[str, Decimal]:
    """Percepciones de IIBB sufridas en gastos aprobados con factura (pago a cuenta del IIBB)."""
    out: dict[str, Decimal] = defaultdict(Decimal)
    ym = func.date_format(Expense.spent_at, "%Y-%m")
    for key, total in (
        db.session.query(ym, func.coalesce(func.sum(Expense.iibb_perception), 0))
        .filter(
            Expense.receipt_kind == RECEIPT_INVOICE,
            Expense.status == EXPENSE_APPROVED,
            Expense.iibb_perception.isnot(None),
            Expense.spent_at >= first,
            Expense.spent_at <= last,
        )
        .group_by(ym)
        .all()
    ):
        out[key] += Decimal(total or 0)
    return out


def _iibb_item(
    key: str,
    base: Decimal,
    rate: Decimal,
    surcharge_pct: Decimal,
    perception: Decimal,
    carry_in: Decimal,
    *,
    carry_manual: bool = False,
    carry_note: str | None = None,
    before_opening: bool = False,
) -> dict:
    taxable = max(_q(base), ZERO)  # con notas de crédito en exceso no hay impuesto negativo
    tax = (taxable * rate / Decimal(100)).quantize(Decimal("0.01"))
    extra = (tax * surcharge_pct / Decimal(100)).quantize(Decimal("0.01"))
    total = tax + extra
    perc = _q(perception)
    carry = _q(carry_in)
    net = total - perc - carry  # percepciones + arrastre a favor = pagos a cuenta
    if net < 0:
        payable, carry_out = ZERO, -net
    else:
        payable, carry_out = net, ZERO
    return {
        "month": key,
        "base": _s(taxable),
        "tax": _s(tax),
        "surcharge": _s(extra),
        "total": _s(total),
        "perception": _s(perc),
        "carry_in": _s(carry),
        "carry_manual": bool(carry_manual),
        "carry_note": carry_note,
        "before_opening": bool(before_opening),
        "payable": _s(payable),
        "in_favor": _s(carry_out),
    }


@bp.get("/iibb/summary")
def iibb_summary():
    """IIBB mensual = alícuota × neto gravado de ventas + adicional − percepciones − arrastre a favor.

    Un saldo a favor se arrastra al mes siguiente. Se puede fijar a mano el saldo inicial de un mes.
    """
    end_first = _parse_month(request.args.get("to"))
    if end_first is None:
        return _error("invalid_month", "El mes debe tener el formato AAAA-MM.")
    months = max(1, min(request.args.get("months", 12, type=int) or 12, MAX_WINDOW))
    start_first = _add_months(end_first, -(months - 1))
    last = _month_end(end_first)
    cfg = iibb_config()

    carry_cfg = _load_carry(IIBB_CARRY_KEY)
    calc_first = start_first
    opening_keys = sorted(k for k in carry_cfg if _parse_month(k) is not None)
    if opening_keys:
        earliest = _parse_month(opening_keys[0])
        floor = _add_months(end_first, -MAX_BACK)
        if earliest < calc_first:
            calc_first = max(earliest, floor)
    total_months = (end_first.year - calc_first.year) * 12 + end_first.month - calc_first.month + 1

    sales = _sales_by_month(calc_first, last)
    perceptions = _iibb_perception_by_month(calc_first, last)
    items = []
    carry = ZERO
    for i in range(total_months):
        key = _month_key(_add_months(calc_first, i))
        manual = carry_cfg.get(key)
        if manual is not None:
            try:
                carry = _q(Decimal(str(manual.get("amount", 0))))
            except Exception:
                pass
        item = _iibb_item(
            key,
            sales.get(key, {}).get("net", ZERO),
            cfg["rate"],
            cfg["surcharge"],
            perceptions.get(key, ZERO),
            carry,
            carry_manual=manual is not None,
            carry_note=(manual or {}).get("note") or None,
            before_opening=bool(opening_keys) and key < opening_keys[0],
        )
        items.append(item)
        carry = Decimal(item["in_favor"])
    items = [it for it in items if it["month"] >= _month_key(start_first)]
    return jsonify(
        {
            "jurisdiction": "Chaco",
            "enabled": cfg["enabled"],
            "rate": fmt_pct(cfg["rate"]),
            "surcharge_pct": fmt_pct(cfg["surcharge"]),
            "items": items,
            "from": _month_key(start_first),
            "to": _month_key(end_first),
        }
    )


@bp.put("/iibb/carry")
def set_iibb_carry():
    """Fija el saldo a favor de IIBB que se arrastra a un mes. Requiere editar."""
    return _set_manual_carry(IIBB_CARRY_KEY)


@bp.delete("/iibb/carry")
def clear_iibb_carry():
    return _clear_manual_carry(IIBB_CARRY_KEY)


# ─────────────────────────────────────────────
# ─────────────────────────────────────────────
# Exportación CSV (Excel es-AR: separador ";" y coma decimal)
# ─────────────────────────────────────────────


def _num(v) -> str:
    return "" if v is None else str(v).replace(".", ",")


def _txt(v) -> str:
    """Texto libre para CSV: neutraliza fórmulas (=, +, -, @) que Excel ejecutaría al abrir el archivo."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@bp.get("/vat/export")
def vat_export():
    first = _parse_month(request.args.get("month"))
    if first is None:
        return _error("invalid_month", "El mes debe tener el formato AAAA-MM.")
    book = (request.args.get("book") or "").strip().lower()
    if book not in ("sales", "purchases"):
        return _error("invalid_book", "Indicá el libro: sales o purchases.")

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    if book == "sales":
        rows = _sales_rows(first)
        w.writerow(["Fecha", "Tipo", "Número", "Cliente", "CUIT/DNI", "Alícuota %", "Neto gravado", "IVA", "Total", "Estimado"])
        for r in rows:
            w.writerow([r["date"], _txt(r["type"]), _txt(r["number"]), _txt(r["counterparty"]), _txt(r["doc"]),
                        _num(r["rate"]), _num(r["net"]), _num(r["iva"]), _num(r["total"]), "SI" if r["estimated"] else ""])
        t = _totals(rows)
        w.writerow(["TOTAL", "", "", "", "", "", _num(t["net"]), _num(t["iva"]), _num(t["total"]), ""])
    else:
        rows = _purchase_rows(first)
        w.writerow(["Fecha", "Tipo", "Número", "Detalle", "CUIT emisor", "Alícuota %", "Neto gravado", "IVA (crédito fiscal)", "Retención/percepción IVA", "Percepción IIBB", "Total", "Observación"])
        for r in rows:
            obs = "Sin detalle de IVA" if r["missing_detail"] else ("No da crédito fiscal" if not r["credit"] else "")
            w.writerow([r["date"], _txt(r["type"]), _txt(r["number"]), _txt(r["counterparty"]), _txt(r["doc"]),
                        _num(r["rate"]), _num(r["net"]), _num(r["iva"]), _num(r.get("withholding")), _num(r.get("iibb_perception")), _num(r["total"]), obs])
        t = _totals(rows)
        wh = sum((Decimal(r["withholding"]) for r in rows if r.get("withholding")), ZERO)
        ib = sum((Decimal(r["iibb_perception"]) for r in rows if r.get("iibb_perception")), ZERO)
        w.writerow(["TOTAL", "", "", "", "", "", _num(t["net"]), _num(t["iva"]), _num(_s(wh)), _num(_s(ib)), _num(t["total"]), ""])

    name = f"libro-iva-{'ventas' if book == 'sales' else 'compras'}-{_month_key(first)}.csv"
    body = "\ufeff" + buf.getvalue()  # BOM: Excel detecta UTF-8
    resp = Response(body, mimetype="text/csv; charset=utf-8")
    resp.headers["Content-Disposition"] = f'attachment; filename="{name}"'
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
