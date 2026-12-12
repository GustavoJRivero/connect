"""Importación y cruce de comprobantes de ARCA ("Mis Comprobantes", exportación CSV).

No hay API pública para listar comprobantes recibidos, así que se importa el CSV que descarga el
usuario desde el portal. El parser es tolerante: detecta el delimitador, la codificación y busca las
columnas por nombre (sin acentos ni puntos), y acepta tanto la versión con una columna por alícuota
como la que trae un único neto y un único IVA.
"""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from .accounting_settings import fmt_pct
from .extensions import db
from .models.arca import ARCA_ISSUED, ARCA_RECEIVED, ArcaVoucher
from .models.cashbox import Expense, RECEIPT_INVOICE
from .models.invoice import Invoice

ZERO = Decimal("0.00")
KNOWN_RATES = ["0", "2.5", "5", "10.5", "21", "27"]
MAX_ROWS = 20000
MAX_ERRORS = 20

# Código ARCA → (letra, es nota de crédito, etiqueta)
VOUCHER_TYPES: dict[int, tuple[str, bool, str]] = {
    1: ("A", False, "Factura A"), 2: ("A", False, "Nota de débito A"), 3: ("A", True, "Nota de crédito A"),
    6: ("B", False, "Factura B"), 7: ("B", False, "Nota de débito B"), 8: ("B", True, "Nota de crédito B"),
    11: ("C", False, "Factura C"), 12: ("C", False, "Nota de débito C"), 13: ("C", True, "Nota de crédito C"),
    51: ("M", False, "Factura M"), 52: ("M", False, "Nota de débito M"), 53: ("M", True, "Nota de crédito M"),
}
CREDITABLE_LETTERS = ("A", "M")
INVOICE_CODES = (1, 6, 11, 51)  # facturas A, B, C, M


class ArcaImportError(ValueError):
    """Error de formato del archivo, con mensaje apto para el usuario."""


# ───────────────────────── Parseo ─────────────────────────


def _norm_header(h: str) -> str:
    s = unicodedata.normalize("NFD", str(h or "")).encode("ascii", "ignore").decode()
    s = s.lower().strip().replace(",", ".")
    s = re.sub(r"(?<=[a-z])\.", "", s)  # "imp." → "imp", pero "2.5%" queda igual
    return re.sub(r"\s+", " ", s)


def parse_number(raw) -> Decimal:
    s = str(raw or "").strip().replace("$", "").replace(" ", "")
    if s in ("", "-"):
        return ZERO
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("()-")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"número inválido: {raw!r}")
    return (-d if neg else d).quantize(Decimal("0.01"))


def parse_date(raw) -> Optional[date]:
    s = str(raw or "").strip()[:10]
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ArcaImportError("No se pudo leer el archivo: codificación desconocida.")


def _find(headers: dict[str, int], *names: str) -> Optional[int]:
    for n in names:
        if n in headers:
            return headers[n]
    return None


def _snap_rate(iva: Decimal, net: Decimal) -> str:
    if net <= 0:
        return "21"
    pct = iva / net * 100
    return min(KNOWN_RATES, key=lambda r: abs(Decimal(r) - pct))


def parse_csv(raw: bytes, direction: str) -> tuple[list[dict], list[str]]:
    """Devuelve (comprobantes, errores). Lanza ArcaImportError si no parece un export de ARCA."""
    text = _decode(raw)
    first = text.splitlines()[0] if text.strip() else ""
    delim = ";" if first.count(";") >= first.count(",") else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    try:
        header_row = next(reader)
    except StopIteration:
        raise ArcaImportError("El archivo está vacío.")

    headers = {_norm_header(h): i for i, h in enumerate(header_row)}
    i_date = _find(headers, "fecha de emision", "fecha")
    i_type = _find(headers, "tipo de comprobante", "tipo comprobante", "tipo")
    i_pos = _find(headers, "punto de venta", "pto de venta", "pto vta")
    i_num = _find(headers, "numero desde", "numero", "nro comprobante")
    i_cae = _find(headers, "cod autorizacion", "codigo de autorizacion", "cae")
    side = "emisor" if direction == ARCA_RECEIVED else "receptor"
    i_doc = _find(headers, f"nro doc {side}", "nro doc")
    i_name = _find(headers, f"denominacion {side}", "denominacion")
    i_fx = _find(headers, "tipo cambio")
    i_cur = _find(headers, "moneda")
    i_net_total = _find(headers, "imp neto gravado total", "neto gravado total", "imp neto gravado")
    i_untaxed = _find(headers, "imp neto no gravado", "neto no gravado")
    i_exempt = _find(headers, "imp op exentas", "op exentas")
    i_other = _find(headers, "otros tributos")
    i_iva_total = _find(headers, "total iva", "iva")
    i_total = _find(headers, "imp total", "importe total", "total")

    if None in (i_date, i_type, i_pos, i_num, i_total):
        raise ArcaImportError(
            "No reconozco el formato. Descargá el CSV desde ARCA → Mis Comprobantes → "
            f"{'Recibidos' if direction == ARCA_RECEIVED else 'Emitidos'} → Exportar."
        )
    # Columnas por alícuota: "Imp. Neto Gravado IVA 21%" y "IVA 21%".
    rate_cols: dict[str, dict[str, int]] = {}
    for h, i in headers.items():
        m = re.match(r"^imp neto gravado iva (\d+(?:\.\d+)?)%$", h)
        if m:
            rate_cols.setdefault(fmt_pct(Decimal(m.group(1))), {})["net"] = i
        m = re.match(r"^iva (\d+(?:\.\d+)?)%$", h)
        if m:
            rate_cols.setdefault(fmt_pct(Decimal(m.group(1))), {})["iva"] = i

    def cell(row, idx):
        return row[idx].strip() if idx is not None and idx < len(row) else ""

    vouchers: list[dict] = []
    errors: list[str] = []
    for n, row in enumerate(reader, start=2):
        if not any(c.strip() for c in row):
            continue
        if len(vouchers) >= MAX_ROWS:
            errors.append(f"Se importaron solo las primeras {MAX_ROWS} filas.")
            break
        try:
            d = parse_date(cell(row, i_date))
            if d is None:
                continue  # filas de totales o basura
            m = re.match(r"\s*(\d+)", cell(row, i_type))
            if not m:
                raise ValueError("tipo de comprobante inválido")
            code = int(m.group(1))
            letter, is_nc, label = VOUCHER_TYPES.get(code, (None, False, cell(row, i_type)[:80]))
            pos = int(re.sub(r"\D", "", cell(row, i_pos)) or 0)
            number = int(re.sub(r"\D", "", cell(row, i_num)) or 0)
            if pos <= 0 or number <= 0:
                raise ValueError("punto de venta o número inválido")

            breakdown = []
            for rate, cols in rate_cols.items():
                net = parse_number(cell(row, cols.get("net"))) if "net" in cols else ZERO
                iva = parse_number(cell(row, cols.get("iva"))) if "iva" in cols else ZERO
                if net != 0 or iva != 0:
                    breakdown.append({"rate": rate, "net": net, "iva": iva})
            net_taxed = parse_number(cell(row, i_net_total)) if i_net_total is not None else ZERO
            iva_total = parse_number(cell(row, i_iva_total)) if i_iva_total is not None else ZERO
            if breakdown:
                if i_net_total is None:
                    net_taxed = sum((b["net"] for b in breakdown), ZERO)
                if i_iva_total is None:
                    iva_total = sum((b["iva"] for b in breakdown), ZERO)
            elif net_taxed != 0 or iva_total != 0:
                breakdown = [{"rate": _snap_rate(iva_total, net_taxed), "net": net_taxed, "iva": iva_total}]

            total = parse_number(cell(row, i_total))
            fx = parse_number(cell(row, i_fx)) if i_fx is not None and cell(row, i_fx) else Decimal(1)
            currency = cell(row, i_cur).upper()
            rate_fx = fx if (currency and currency not in ("PES", "ARS", "$") and fx > 0) else Decimal(1)

            def ars(v: Decimal, _fx: Decimal = rate_fx) -> Decimal:
                return (v * _fx).quantize(Decimal("0.01"))

            doc = re.sub(r"\D", "", cell(row, i_doc))
            vouchers.append(
                {
                    "direction": direction,
                    "voucher_date": d,
                    "type_code": code,
                    "letter": letter,
                    "is_credit_note": is_nc,
                    "type_label": label,
                    "point_of_sale": pos,
                    "number": number,
                    "cae": cell(row, i_cae)[:32] or None,
                    "counterparty_doc": doc[:20],
                    "counterparty_name": cell(row, i_name)[:200] or None,
                    "net_taxed": ars(net_taxed),
                    "net_untaxed": ars(parse_number(cell(row, i_untaxed))) if i_untaxed is not None else ZERO,
                    "exempt": ars(parse_number(cell(row, i_exempt))) if i_exempt is not None else ZERO,
                    "other_taxes": ars(parse_number(cell(row, i_other))) if i_other is not None else ZERO,
                    "iva_amount": ars(iva_total),
                    "total": ars(total),
                    "iva_breakdown": [
                        {"rate": b["rate"], "net": str(ars(b["net"])), "iva": str(ars(b["iva"]))} for b in breakdown
                    ],
                }
            )
        except (ValueError, IndexError) as e:
            if len(errors) < MAX_ERRORS:
                errors.append(f"Fila {n}: {e}")
    if not vouchers:
        raise ArcaImportError("No encontré comprobantes en el archivo." + (f" {errors[0]}" if errors else ""))
    return vouchers, errors


def upsert_vouchers(vouchers: list[dict], user_id: Optional[int]) -> dict:
    created = updated = 0

    def key_of(d) -> tuple:
        get = d.get if isinstance(d, dict) else lambda k: getattr(d, k)
        return (get("direction"), get("counterparty_doc"), get("type_code"), get("point_of_sale"), get("number"))

    # Una sola consulta con lo ya importado (en vez de una por fila).
    directions = {v["direction"] for v in vouchers}
    existing = {
        key_of(r): r for r in ArcaVoucher.query.filter(ArcaVoucher.direction.in_(directions)).all()
    }
    for v in vouchers:
        row = existing.get(key_of(v))
        data = {k: val for k, val in v.items() if k != "iva_breakdown"}
        data["iva_breakdown"] = json.dumps(v["iva_breakdown"])
        if row:
            for k, val in data.items():
                setattr(row, k, val)  # conserva `ignored`
            row.updated_at = datetime.utcnow()
            updated += 1
        else:
            row = ArcaVoucher(imported_by_user_id=user_id, **data)
            db.session.add(row)
            existing[key_of(v)] = row
            created += 1
    db.session.commit()
    dates = [v["voucher_date"] for v in vouchers]
    return {"created": created, "updated": updated, "from": min(dates).isoformat(), "to": max(dates).isoformat()}


# ───────────────────────── Cruce ─────────────────────────


def voucher_number(v: ArcaVoucher) -> str:
    return f"{int(v.point_of_sale):05d}-{int(v.number):08d}"


def sign(v: ArcaVoucher) -> int:
    return -1 if v.is_credit_note else 1


def received_matches(vouchers: list[ArcaVoucher]) -> dict[int, Expense]:
    """voucher.id → gasto con factura cargado con el mismo CUIT y número."""
    docs = {v.counterparty_doc for v in vouchers if v.counterparty_doc}
    if not docs:
        return {}
    nums = {voucher_number(v) for v in vouchers}
    by_key: dict[tuple[str, str], list[Expense]] = {}
    for e in Expense.query.filter(
        Expense.receipt_kind == RECEIPT_INVOICE,
        Expense.status != "REJECTED",
        Expense.issuer_cuit.in_(docs),
        Expense.invoice_number.in_(nums),
    ).all():
        by_key.setdefault((e.issuer_cuit, e.invoice_number), []).append(e)
    out = {}
    for v in vouchers:
        if not is_invoice_voucher(v):
            continue  # notas de crédito/débito tienen su propia numeración: no son la factura cargada
        candidates = by_key.get((v.counterparty_doc, voucher_number(v)))
        if not candidates:
            continue
        letter = "A" if v.letter == "M" else v.letter
        # Si hay varias con el mismo número (A y B), se prefiere la del mismo tipo.
        out[v.id] = next((e for e in candidates if e.invoice_type == letter), candidates[0])
    return out


def is_invoice_voucher(v: ArcaVoucher) -> bool:
    """Facturas (o tipos que no conocemos). Las notas de crédito/débito no se cruzan con gastos."""
    return v.type_code in INVOICE_CODES or v.type_code not in VOUCHER_TYPES


def issued_matches(vouchers: list[ArcaVoucher]) -> dict[int, Invoice]:
    """voucher.id → factura del sistema con la misma letra, punto de venta y número."""
    if not vouchers:
        return {}
    pos = {v.point_of_sale for v in vouchers}
    nums = {v.number for v in vouchers}
    by_key: dict[tuple[str, int, int], Invoice] = {}
    for inv in Invoice.query.filter(
        Invoice.is_deleted.is_(False),
        Invoice.cbte_number.in_(nums),
        Invoice.point_of_sale.in_(pos),
    ).all():
        by_key[(inv.invoice_type, int(inv.point_of_sale), int(inv.cbte_number))] = inv
    out = {}
    for v in vouchers:
        if not is_invoice_voucher(v):
            continue
        inv = by_key.get((v.letter or "", int(v.point_of_sale), int(v.number)))
        if inv is not None:
            out[v.id] = inv
    return out


def unmatched_vouchers(direction: str, d_from: date, d_to: date) -> list[ArcaVoucher]:
    """Comprobantes de ARCA del período sin contraparte en el sistema y no ignorados (van al libro de IVA)."""
    rows = (
        ArcaVoucher.query.filter(
            ArcaVoucher.direction == direction,
            ArcaVoucher.ignored.is_(False),
            ArcaVoucher.voucher_date >= d_from,
            ArcaVoucher.voucher_date <= d_to,
        )
        .order_by(ArcaVoucher.voucher_date, ArcaVoucher.id)
        .all()
    )
    matched = received_matches(rows) if direction == ARCA_RECEIVED else issued_matches(rows)
    return [v for v in rows if v.id not in matched]


def breakdown_of(v: ArcaVoucher) -> list[dict]:
    try:
        data = json.loads(v.iva_breakdown or "[]")
    except ValueError:
        data = []
    return data if isinstance(data, list) else []
