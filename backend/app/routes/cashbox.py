"""Ingresos y egresos: ingresos (pagos + manuales), egresos con comprobante y rendición.

Reglas:
- Los ingresos "automáticos" son los pagos de clientes (`payments`); no se duplican.
- Los gastos los pueden cargar operadores. Hay un tope diario global (suma de los gastos
  aprobados cargados hoy por todos); si un operador lo supera, el gasto queda PENDING hasta
  que un admin lo apruebe o rechace. Los admins no tienen tope.
- Comprobante: factura (número + CUIT del emisor, sin imagen: se consulta en ARCA) u otro
  comprobante (foto, recomprimida en el servidor).
- La rendición (diaria/semanal) cuenta solo el efectivo.
"""
from __future__ import annotations

import logging
from collections import defaultdict
import calendar
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request, send_file
from sqlalchemy import func, or_

from ..accounting_settings import fmt_pct, iva_rate_set, iva_rates
from ..acl import current_staff_user
from ..cashbox_utils import (
    ReceiptError,
    compress_receipt,
    delete_receipt,
    format_cuit,
    normalize_cuit,
    normalize_invoice_number,
    resolve_receipt,
    save_receipt,
)
from ..extensions import db
from ..models.cashbox import (
    CAT_EXPENSE,
    CAT_INCOME,
    CAT_KINDS,
    CLOSE_APPROVED,
    CLOSE_PENDING,
    CLOSE_REJECTED,
    CLOSE_STATUSES,
    COST_FIXED,
    COST_TYPES,
    COST_VARIABLE,
    CashCategory,
    CashClose,
    CashRecurringExpense,
    EXPENSE_APPROVED,
    EXPENSE_PENDING,
    EXPENSE_REJECTED,
    EXPENSE_STATUSES,
    RECEIPT_INVOICE,
    RECEIPT_OTHER,
    Expense,
    ManualIncome,
)
from ..models.client import Client
from ..models.payment import Payment
from ..models.setting import Setting
from ..models.user import User
from ..timezone import iso_utc, today_local

logger = logging.getLogger(__name__)

bp = Blueprint("cashbox", __name__, url_prefix="/api/cashbox")

LIMIT_KEY = "cashbox.daily_expense_limit"
DEFAULT_DAILY_LIMIT = Decimal("200000")
MAX_AMOUNT = Decimal("99999999.99")
# Un operador puede cargar gastos de hasta este tiempo atrás (el tope se mide por día de carga).
OPERATOR_MAX_BACKDATE_DAYS = 31
MAX_RANGE_DAYS = 366
INVOICE_TYPES = ("A", "B", "C")
EXPENSE_METHODS = {"CASH", "TRANSFER", "CARD"}
INCOME_METHODS = {"CASH", "TRANSFER", "CARD", "MERCADOPAGO"}


def _error(code: str, message: str, status: int = 400, **extra):
    return jsonify({"error": code, "message": message, **extra}), status


def _money(value) -> str:
    return str(Decimal(value or 0).quantize(Decimal("0.01")))


def _parse_amount(raw):
    try:
        amount = Decimal(str(raw).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None
    if not amount.is_finite() or amount <= 0 or amount > MAX_AMOUNT:
        return None
    return amount.quantize(Decimal("0.01"))


def _parse_date(raw, default: date | None = None) -> date | None:
    if raw in (None, ""):
        return default
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        return None


def _get_limit() -> Decimal:
    row = db.session.get(Setting, LIMIT_KEY)
    raw = (row.value if row else None) or ""
    if raw.strip() == "":
        return DEFAULT_DAILY_LIMIT
    try:
        return max(Decimal(raw.strip()), Decimal("0"))
    except InvalidOperation:
        return DEFAULT_DAILY_LIMIT


def _spent_today(day: date) -> Decimal:
    """Suma de gastos aprobados cargados `day` por todos los usuarios (base del tope)."""
    total = (
        db.session.query(func.coalesce(func.sum(Expense.amount), 0))
        .filter(
            Expense.loaded_on == day,
            Expense.status == EXPENSE_APPROVED,
            Expense.amount_pending.is_(False),
        )
        .scalar()
    )
    return Decimal(total or 0)


def _category_to_dict(c: CashCategory) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "cost_type": c.cost_type,
        "kind": c.kind,
        "active": bool(c.active),
        "sort_order": int(c.sort_order or 0),
    }


def _recurring_to_dict(r: CashRecurringExpense, cat: CashCategory | None = None) -> dict:
    cat = cat or r.category
    return {
        "id": r.id,
        "category_id": r.category_id,
        "category": _category_to_dict(cat) if cat else None,
        "detail": r.detail,
        "default_amount": _money(r.default_amount) if r.default_amount is not None else None,
        "payment_method": r.payment_method,
        "day_of_month": int(r.day_of_month),
        "active": bool(r.active),
    }


def _resolve_category(raw_id, kind: str) -> tuple[CashCategory | None, str | None, object | None]:
    """Devuelve (categoría, cost_type, error_response). Categoría opcional."""
    if raw_id in (None, "", 0, "0"):
        return None, None, None
    try:
        cid = int(raw_id)
    except (TypeError, ValueError):
        return None, None, _error("invalid_category", "La categoría no es válida.")
    cat = db.session.get(CashCategory, cid)
    if not cat or not cat.active:
        return None, None, _error("invalid_category", "La categoría no existe o está desactivada.")
    if cat.kind != kind:
        return None, None, _error("invalid_category", "Esa categoría no aplica a este tipo de movimiento.")
    return cat, cat.cost_type, None


def _months_in_range(d_from: date, d_to: date):
    y, m = d_from.year, d_from.month
    while (y, m) <= (d_to.year, d_to.month):
        yield y, m
        m += 1
        if m > 12:
            m = 1
            y += 1


def _day_in_month(year: int, month: int, day: int) -> date:
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(max(1, day), last))


def _ensure_recurring_stubs(d_from: date | None, d_to: date | None) -> int:
    """Materializa gastos CF del mes como stubs `amount_pending` (sin sumar a totales)."""
    today = today_local()
    start = d_from or date(today.year, today.month, 1)
    end = d_to or today
    if start > end:
        return 0
    # No crear stubs de meses futuros.
    current_month = date(today.year, today.month, 1)
    created = 0
    templates = (
        CashRecurringExpense.query.filter(CashRecurringExpense.active.is_(True))
        .order_by(CashRecurringExpense.id)
        .all()
    )
    if not templates:
        return 0
    for y, m in _months_in_range(start, end):
        month_start = date(y, m, 1)
        if month_start > current_month:
            continue
        if m == 12:
            month_end_excl = date(y + 1, 1, 1)
        else:
            month_end_excl = date(y, m + 1, 1)
        for tmpl in templates:
            exists = (
                Expense.query.filter(
                    Expense.recurring_id == tmpl.id,
                    Expense.spent_at >= month_start,
                    Expense.spent_at < month_end_excl,
                    Expense.status != EXPENSE_REJECTED,
                )
                .order_by(Expense.id.desc())
                .first()
            )
            if exists:
                continue
            spent = _day_in_month(y, m, int(tmpl.day_of_month or 1))
            if spent > today:
                spent = today if month_start == current_month else _day_in_month(y, m, 1)
            cat = tmpl.category
            detail = (tmpl.detail or "").strip() or (cat.name if cat else "Gasto fijo")
            expense = Expense(
                loaded_on=today,
                spent_at=spent,
                amount=Decimal("0.00"),
                detail=detail[:500],
                payment_method=tmpl.payment_method or "CASH",
                category_id=tmpl.category_id,
                cost_type=COST_FIXED,
                recurring_id=tmpl.id,
                amount_pending=True,
                receipt_kind=RECEIPT_OTHER,
                status=EXPENSE_APPROVED,
                over_limit=False,
                created_by_user_id=None,
            )
            db.session.add(expense)
            created += 1
    if created:
        db.session.commit()
    return created


def _locking_close(day: date):
    """Rendición (pendiente o aprobada) que cubre `day`: bloquea cargar/borrar movimientos."""
    return (
        CashClose.query.filter(
            CashClose.status.in_([CLOSE_PENDING, CLOSE_APPROVED]),
            CashClose.from_date <= day,
            CashClose.to_date >= day,
        )
        .order_by(CashClose.id.desc())
        .first()
    )


def _locked_error(day: date, close: CashClose):
    state = "aprobada" if close.status == CLOSE_APPROVED else "pendiente de aprobación"
    return _error(
        "period_closed",
        f"El {day.strftime('%d/%m/%Y')} pertenece a la rendición #{close.id} "
        f"({close.from_date.strftime('%d/%m/%Y')} al {close.to_date.strftime('%d/%m/%Y')}), {state}. "
        "Un administrador debe reabrirla para modificar ese período.",
        409,
    )


def _users_by_id(ids) -> dict[int, User]:
    ids = {int(i) for i in ids if i}
    if not ids:
        return {}
    return {u.id: u for u in User.query.filter(User.id.in_(ids)).all()}


def _user_ref(users: dict[int, User], user_id):
    u = users.get(int(user_id)) if user_id else None
    return {"id": u.id, "username": u.username, "full_name": u.full_name} if u else None


def _expense_to_dict(e: Expense, users: dict[int, User], categories: dict[int, CashCategory] | None = None) -> dict:
    cat = None
    if e.category_id:
        if categories is not None:
            cat = categories.get(int(e.category_id))
        else:
            cat = db.session.get(CashCategory, e.category_id)
    suggested = None
    if e.amount_pending and e.recurring_id:
        tmpl = db.session.get(CashRecurringExpense, e.recurring_id)
        if tmpl and tmpl.default_amount is not None:
            suggested = _money(tmpl.default_amount)
    return {
        "id": e.id,
        "created_at": iso_utc(e.created_at),
        "loaded_on": e.loaded_on.isoformat() if e.loaded_on else None,
        "spent_at": e.spent_at.isoformat() if e.spent_at else None,
        "amount": _money(e.amount),
        "detail": e.detail,
        "payment_method": e.payment_method,
        "category_id": e.category_id,
        "category": _category_to_dict(cat) if cat else None,
        "cost_type": e.cost_type,
        "recurring_id": e.recurring_id,
        "amount_pending": bool(e.amount_pending),
        "default_amount": suggested,
        "receipt_kind": e.receipt_kind,
        "invoice_number": e.invoice_number,
        "invoice_type": e.invoice_type,
        "net_amount": _money(e.net_amount) if e.net_amount is not None else None,
        "iva_rate": fmt_pct(Decimal(e.iva_rate)) if e.iva_rate is not None else None,
        "iva_amount": _money(e.iva_amount) if e.iva_amount is not None else None,
        "iva_withholding": _money(e.iva_withholding) if e.iva_withholding is not None else None,
        "iibb_perception": _money(e.iibb_perception) if e.iibb_perception is not None else None,
        "issuer_cuit": e.issuer_cuit,
        "issuer_cuit_formatted": format_cuit(e.issuer_cuit),
        "has_receipt_image": bool(e.receipt_path),
        "status": e.status,
        "over_limit": bool(e.over_limit),
        "created_by": _user_ref(users, e.created_by_user_id),
        "decided_by": _user_ref(users, e.decided_by_user_id),
        "decided_at": iso_utc(e.decided_at),
        "decision_note": e.decision_note,
    }


def _income_to_dict(i: ManualIncome, users: dict[int, User], categories: dict[int, CashCategory] | None = None) -> dict:
    cat = None
    if i.category_id:
        if categories is not None:
            cat = categories.get(int(i.category_id))
        else:
            cat = db.session.get(CashCategory, i.category_id)
    return {
        "id": i.id,
        "created_at": iso_utc(i.created_at),
        "received_at": i.received_at.isoformat() if i.received_at else None,
        "amount": _money(i.amount),
        "method": i.method,
        "detail": i.detail,
        "category_id": i.category_id,
        "category": _category_to_dict(cat) if cat else None,
        "cost_type": i.cost_type,
        "created_by": _user_ref(users, i.created_by_user_id),
    }


def _read_body() -> dict:
    """Los gastos llegan como multipart (con foto) o JSON."""
    if request.mimetype and request.mimetype.startswith("multipart/"):
        return request.form.to_dict()
    return request.get_json(silent=True) or {}


def _range_from_args(default_today: bool = True):
    today = today_local()
    d_from = _parse_date(request.args.get("from"), today if default_today else None)
    d_to = _parse_date(request.args.get("to"), today if default_today else None)
    if d_from is None and request.args.get("from"):
        return None, None, _error("invalid_from", "La fecha «desde» no es válida.")
    if d_to is None and request.args.get("to"):
        return None, None, _error("invalid_to", "La fecha «hasta» no es válida.")
    if d_from and d_to:
        if d_from > d_to:
            return None, None, _error("invalid_range", "La fecha «desde» no puede ser posterior a «hasta».")
        if (d_to - d_from).days > MAX_RANGE_DAYS:
            return None, None, _error("range_too_large", "El rango no puede superar un año.")
    return d_from, d_to, None


# ─────────────────────────────────────────────
# Configuración (tope diario)
# ─────────────────────────────────────────────


@bp.get("/config")
def get_config():
    limit = _get_limit()
    today = today_local()
    return jsonify(
        {
            "daily_expense_limit": _money(limit),
            "limit_enabled": limit > 0,
            "spent_today": _money(_spent_today(today)),
            "today": today.isoformat(),
            "iva_rates": iva_rates(),
        }
    )


@bp.put("/config")
def update_config():
    """Solo administradores (ver `ENDPOINT_OVERRIDES` en acl.py)."""
    data = request.get_json(silent=True) or {}
    raw = data.get("daily_expense_limit")
    try:
        limit = Decimal(str(raw).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        return _error("invalid_limit", "Ingresá un monto válido (0 desactiva el tope).")
    if not limit.is_finite() or limit < 0 or limit > MAX_AMOUNT:
        return _error("invalid_limit", "Ingresá un monto válido (0 desactiva el tope).")
    limit = limit.quantize(Decimal("0.01"))

    row = db.session.get(Setting, LIMIT_KEY)
    if row:
        row.value = str(limit)
    else:
        db.session.add(Setting(key=LIMIT_KEY, value=str(limit)))
    db.session.commit()
    return get_config()


# ─────────────────────────────────────────────
# Categorías (CF / CV)
# ─────────────────────────────────────────────


@bp.get("/categories")
def list_categories():
    kind = (request.args.get("kind") or "").strip().upper()
    include_inactive = str(request.args.get("all") or "").lower() in ("1", "true", "yes")
    q = CashCategory.query
    if kind:
        if kind not in CAT_KINDS:
            return _error("invalid_kind", "Tipo de categoría inválido.")
        q = q.filter(CashCategory.kind == kind)
    if not include_inactive:
        q = q.filter(CashCategory.active.is_(True))
    rows = q.order_by(CashCategory.kind, CashCategory.sort_order, CashCategory.name, CashCategory.id).all()
    return jsonify({"items": [_category_to_dict(r) for r in rows]})


@bp.post("/categories")
def create_category():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    if len(name) < 2:
        return _error("name_required", "Ingresá el nombre de la categoría.")
    if len(name) > 80:
        return _error("name_too_long", "El nombre no puede superar los 80 caracteres.")
    kind = str(data.get("kind") or CAT_EXPENSE).strip().upper()
    if kind not in CAT_KINDS:
        return _error("invalid_kind", "Indicá si es categoría de gasto o de ingreso.")
    cost_type = None
    if kind == CAT_EXPENSE:
        cost_type = str(data.get("cost_type") or "").strip().upper()
        if cost_type not in COST_TYPES:
            return _error("invalid_cost_type", "Indicá si es CF (fijo) o CV (variable).")
    try:
        sort_order = int(data.get("sort_order") or 0)
    except (TypeError, ValueError):
        sort_order = 0
    row = CashCategory(name=name, cost_type=cost_type, kind=kind, active=True, sort_order=sort_order)
    db.session.add(row)
    db.session.commit()
    return jsonify(_category_to_dict(row)), 201


@bp.put("/categories/<int:category_id>")
def update_category(category_id: int):
    row = db.session.get(CashCategory, category_id)
    if not row:
        return _error("not_found", "Categoría no encontrada.", 404)
    data = request.get_json(silent=True) or {}
    if "name" in data:
        name = str(data.get("name") or "").strip()
        if len(name) < 2:
            return _error("name_required", "Ingresá el nombre de la categoría.")
        if len(name) > 80:
            return _error("name_too_long", "El nombre no puede superar los 80 caracteres.")
        row.name = name
    if "kind" in data:
        kind = str(data.get("kind") or "").strip().upper()
        if kind not in CAT_KINDS:
            return _error("invalid_kind", "Indicá si es categoría de gasto o de ingreso.")
        row.kind = kind
        if kind == CAT_INCOME:
            row.cost_type = None
    if "cost_type" in data:
        if row.kind == CAT_INCOME:
            row.cost_type = None
        else:
            cost_type = str(data.get("cost_type") or "").strip().upper()
            if cost_type not in COST_TYPES:
                return _error("invalid_cost_type", "Indicá si es CF (fijo) o CV (variable).")
            row.cost_type = cost_type
    if "active" in data:
        row.active = bool(data.get("active"))
    if "sort_order" in data:
        try:
            row.sort_order = int(data.get("sort_order") or 0)
        except (TypeError, ValueError):
            return _error("invalid_sort_order", "El orden no es válido.")
    db.session.commit()
    return jsonify(_category_to_dict(row))


@bp.delete("/categories/<int:category_id>")
def delete_category(category_id: int):
    row = db.session.get(CashCategory, category_id)
    if not row:
        return _error("not_found", "Categoría no encontrada.", 404)
    in_use = (
        Expense.query.filter(Expense.category_id == category_id).count()
        + ManualIncome.query.filter(ManualIncome.category_id == category_id).count()
        + CashRecurringExpense.query.filter(CashRecurringExpense.category_id == category_id).count()
    )
    if in_use:
        row.active = False
        db.session.commit()
        return jsonify({"status": "deactivated", "category": _category_to_dict(row)})
    db.session.delete(row)
    db.session.commit()
    return jsonify({"status": "ok"})


# ─────────────────────────────────────────────
# Gastos fijos mensuales (plantillas CF)
# ─────────────────────────────────────────────


@bp.get("/recurring")
def list_recurring():
    include_inactive = str(request.args.get("all") or "").lower() in ("1", "true", "yes")
    q = CashRecurringExpense.query
    if not include_inactive:
        q = q.filter(CashRecurringExpense.active.is_(True))
    rows = q.order_by(CashRecurringExpense.id).all()
    return jsonify({"items": [_recurring_to_dict(r) for r in rows]})


@bp.post("/recurring")
def create_recurring():
    data = request.get_json(silent=True) or {}
    cat, cost_type, err = _resolve_category(data.get("category_id"), CAT_EXPENSE)
    if err:
        return err
    if not cat:
        return _error("category_required", "Elegí una categoría CF para el gasto fijo.")
    if cat.cost_type != COST_FIXED:
        return _error("not_fixed", "Los gastos que se repiten cada mes deben usar una categoría CF.")
    detail = str(data.get("detail") or cat.name).strip()
    if len(detail) < 2:
        return _error("detail_required", "Escribí el detalle del gasto fijo.")
    if len(detail) > 500:
        return _error("detail_too_long", "El detalle no puede superar los 500 caracteres.")
    method = str(data.get("payment_method") or "CASH").strip().upper()
    if method not in EXPENSE_METHODS:
        return _error("invalid_method", "Medio de pago inválido.")
    try:
        day = int(data.get("day_of_month") or 1)
    except (TypeError, ValueError):
        day = 1
    if day < 1 or day > 28:
        return _error("invalid_day", "El día del mes debe estar entre 1 y 28.")
    default_amount = None
    if data.get("default_amount") not in (None, ""):
        default_amount = _parse_amount(data.get("default_amount"))
        if default_amount is None:
            return _error("invalid_amount", "El monto sugerido no es válido.")
    row = CashRecurringExpense(
        category_id=cat.id,
        detail=detail,
        default_amount=default_amount,
        payment_method=method,
        day_of_month=day,
        active=True,
    )
    db.session.add(row)
    db.session.commit()
    # Materializar el mes actual de una.
    _ensure_recurring_stubs(None, None)
    return jsonify(_recurring_to_dict(row, cat)), 201


@bp.put("/recurring/<int:recurring_id>")
def update_recurring(recurring_id: int):
    row = db.session.get(CashRecurringExpense, recurring_id)
    if not row:
        return _error("not_found", "Gasto fijo no encontrado.", 404)
    data = request.get_json(silent=True) or {}
    if "category_id" in data:
        cat, _, err = _resolve_category(data.get("category_id"), CAT_EXPENSE)
        if err:
            return err
        if not cat:
            return _error("category_required", "Elegí una categoría CF.")
        if cat.cost_type != COST_FIXED:
            return _error("not_fixed", "Los gastos que se repiten cada mes deben usar una categoría CF.")
        row.category_id = cat.id
    if "detail" in data:
        detail = str(data.get("detail") or "").strip()
        if len(detail) < 2:
            return _error("detail_required", "Escribí el detalle del gasto fijo.")
        if len(detail) > 500:
            return _error("detail_too_long", "El detalle no puede superar los 500 caracteres.")
        row.detail = detail
    if "payment_method" in data:
        method = str(data.get("payment_method") or "").strip().upper()
        if method not in EXPENSE_METHODS:
            return _error("invalid_method", "Medio de pago inválido.")
        row.payment_method = method
    if "day_of_month" in data:
        try:
            day = int(data.get("day_of_month") or 1)
        except (TypeError, ValueError):
            return _error("invalid_day", "El día del mes debe estar entre 1 y 28.")
        if day < 1 or day > 28:
            return _error("invalid_day", "El día del mes debe estar entre 1 y 28.")
        row.day_of_month = day
    if "default_amount" in data:
        if data.get("default_amount") in (None, ""):
            row.default_amount = None
        else:
            default_amount = _parse_amount(data.get("default_amount"))
            if default_amount is None:
                return _error("invalid_amount", "El monto sugerido no es válido.")
            row.default_amount = default_amount
    if "active" in data:
        row.active = bool(data.get("active"))
    db.session.commit()
    return jsonify(_recurring_to_dict(row))


@bp.delete("/recurring/<int:recurring_id>")
def delete_recurring(recurring_id: int):
    row = db.session.get(CashRecurringExpense, recurring_id)
    if not row:
        return _error("not_found", "Gasto fijo no encontrado.", 404)
    # Desactivar: conserva historial de stubs ya creados.
    row.active = False
    db.session.commit()
    return jsonify({"status": "deactivated", "recurring": _recurring_to_dict(row)})


# ─────────────────────────────────────────────
# Gastos
# ─────────────────────────────────────────────


@bp.get("/expenses")
def list_expenses():
    d_from, d_to, err = _range_from_args(default_today=False)
    if err:
        return err
    _ensure_recurring_stubs(d_from, d_to)
    q = Expense.query
    if d_from:
        q = q.filter(Expense.spent_at >= d_from)
    if d_to:
        q = q.filter(Expense.spent_at <= d_to)
    status = (request.args.get("status") or "").strip().upper()
    amount_pending = (request.args.get("amount_pending") or "").strip().lower()
    if amount_pending in ("1", "true", "yes"):
        q = q.filter(Expense.amount_pending.is_(True))
    elif amount_pending in ("0", "false", "no"):
        q = q.filter(Expense.amount_pending.is_(False))
    if status:
        if status not in EXPENSE_STATUSES:
            return _error("invalid_status", "Estado inválido.")
        q = q.filter(Expense.status == status)

    limit = max(1, min(request.args.get("limit", 50, type=int) or 50, 200))
    offset = max(0, request.args.get("offset", 0, type=int) or 0)
    total = q.order_by(None).count()
    rows = q.order_by(
        Expense.amount_pending.desc(),
        Expense.spent_at.desc(),
        Expense.id.desc(),
    ).offset(offset).limit(limit).all()
    users = _users_by_id([r.created_by_user_id for r in rows] + [r.decided_by_user_id for r in rows])
    cat_ids = {int(r.category_id) for r in rows if r.category_id}
    categories = {
        c.id: c for c in CashCategory.query.filter(CashCategory.id.in_(cat_ids)).all()
    } if cat_ids else {}
    pending_count = Expense.query.filter(Expense.status == EXPENSE_PENDING).count()
    ap_q = Expense.query.filter(Expense.amount_pending.is_(True))
    if d_from:
        ap_q = ap_q.filter(Expense.spent_at >= d_from)
    if d_to:
        ap_q = ap_q.filter(Expense.spent_at <= d_to)
    amount_pending_count = ap_q.count()
    return jsonify(
        {
            "items": [_expense_to_dict(r, users, categories) for r in rows],
            "total": int(total),
            "limit": limit,
            "offset": offset,
            "pending_count": pending_count,
            "amount_pending_count": int(amount_pending_count),
        }
    )


@bp.post("/expenses")
def create_expense():
    """Carga un gasto. `multipart/form-data` con `receipt` (imagen) o JSON si es factura."""
    user = current_staff_user()
    data = _read_body()
    today = today_local()

    detail = str(data.get("detail") or "").strip()
    if len(detail) < 3:
        return _error("detail_required", "Escribí el detalle del gasto.")
    if len(detail) > 500:
        return _error("detail_too_long", "El detalle no puede superar los 500 caracteres.")

    amount = _parse_amount(data.get("amount"))
    if amount is None:
        return _error("invalid_amount", "Ingresá un monto válido mayor a cero.")

    spent_at = _parse_date(data.get("spent_at"), today)
    if spent_at is None:
        return _error("invalid_spent_at", "La fecha del gasto no es válida.")
    if spent_at > today:
        return _error("future_date", "La fecha del gasto no puede ser futura.")
    if not user.is_admin and (today - spent_at).days > OPERATOR_MAX_BACKDATE_DAYS:
        return _error(
            "date_too_old",
            f"Solo podés cargar gastos de los últimos {OPERATOR_MAX_BACKDATE_DAYS} días. Pedile a un administrador que lo cargue.",
        )

    locked = _locking_close(spent_at)
    if locked:
        return _locked_error(spent_at, locked)

    method = str(data.get("payment_method") or "CASH").strip().upper()
    if method not in EXPENSE_METHODS:
        return _error("invalid_method", "Medio de pago inválido.")

    cat, cost_type, cat_err = _resolve_category(data.get("category_id"), CAT_EXPENSE)
    if cat_err:
        return cat_err

    kind = str(data.get("receipt_kind") or "").strip().upper()
    if kind not in (RECEIPT_INVOICE, RECEIPT_OTHER):
        return _error("invalid_receipt_kind", "Indicá si el comprobante es una factura u otro comprobante.")

    upload = request.files.get("receipt")
    has_upload = bool(upload and upload.filename)

    invoice_number = None
    issuer_cuit = None
    image_bytes = None
    invoice_type = None
    net_amount = iva_rate = iva_amount = iva_withholding = iibb_perception = None

    if kind == RECEIPT_INVOICE:
        if has_upload:
            return _error(
                "invoice_image_not_allowed",
                "Las facturas no se suben como imagen: cargá el número y el CUIT del emisor, se consultan en ARCA.",
            )
        invoice_number = normalize_invoice_number(data.get("invoice_number"))
        if not invoice_number:
            return _error("invalid_invoice_number", "El número de factura debe tener el formato 0001-00001234.")
        issuer_cuit = normalize_cuit(data.get("issuer_cuit"))
        if not issuer_cuit:
            return _error("invalid_cuit", "El CUIT del emisor no es válido.")
        invoice_type = str(data.get("invoice_type") or "").strip().upper()
        if invoice_type not in INVOICE_TYPES:
            return _error("invalid_invoice_type", "Indicá el tipo de factura (A, B o C).")
        if invoice_type == "A":
            net_amount = _parse_amount(data.get("net_amount"))
            if net_amount is None:
                return _error("invalid_net", "Ingresá el neto gravado de la factura A.")
            try:
                iva_rate = Decimal(str(data.get("iva_rate")).strip().replace(",", ".")).quantize(Decimal("0.01"))
            except (InvalidOperation, AttributeError):
                iva_rate = None
            if iva_rate is None or iva_rate not in iva_rate_set():
                return _error("invalid_iva_rate", "Elegí la alícuota de IVA de la factura.")
            expected_iva = (net_amount * iva_rate / Decimal(100)).quantize(Decimal("0.01"))
            raw_iva = data.get("iva_amount")
            if raw_iva in (None, ""):
                iva_amount = expected_iva
            else:
                try:
                    iva_amount = Decimal(str(raw_iva).strip().replace(",", ".")).quantize(Decimal("0.01"))
                except (InvalidOperation, AttributeError):
                    iva_amount = None
                if iva_amount is None or not iva_amount.is_finite() or iva_amount < 0 or iva_amount > MAX_AMOUNT:
                    return _error("invalid_iva", "El IVA de la factura no es válido.")
                if abs(iva_amount - expected_iva) > Decimal("1.00"):
                    return _error(
                        "iva_mismatch",
                        f"El IVA no coincide con el neto y la alícuota (esperado {_money(expected_iva)}).",
                    )
            raw_wh = data.get("iva_withholding")
            if raw_wh not in (None, ""):
                try:
                    iva_withholding = Decimal(str(raw_wh).strip().replace(",", ".")).quantize(Decimal("0.01"))
                except (InvalidOperation, AttributeError):
                    iva_withholding = None
                if (
                    iva_withholding is None
                    or not iva_withholding.is_finite()
                    or iva_withholding < 0
                    or iva_withholding > MAX_AMOUNT
                ):
                    return _error("invalid_iva_withholding", "La retención de IVA no es válida.")
                if iva_withholding == 0:
                    iva_withholding = None
            if net_amount + iva_amount + (iva_withholding or Decimal(0)) > amount + Decimal("0.01"):
                return _error(
                    "iva_exceeds_total",
                    "El neto, el IVA y la retención no pueden superar el total de la factura.",
                )
        raw_ib = data.get("iibb_perception")
        if raw_ib not in (None, ""):
            try:
                iibb_perception = Decimal(str(raw_ib).strip().replace(",", ".")).quantize(Decimal("0.01"))
            except (InvalidOperation, AttributeError):
                iibb_perception = None
            if (
                iibb_perception is None
                or not iibb_perception.is_finite()
                or iibb_perception < 0
                or iibb_perception > MAX_AMOUNT
            ):
                return _error("invalid_iibb_perception", "La percepción de IIBB no es válida.")
            if iibb_perception == 0:
                iibb_perception = None
        if (
            (net_amount or Decimal(0))
            + (iva_amount or Decimal(0))
            + (iva_withholding or Decimal(0))
            + (iibb_perception or Decimal(0))
            > amount + Decimal("0.01")
        ):
            return _error(
                "taxes_exceed_total",
                "El IVA, las retenciones y las percepciones no pueden superar el total de la factura.",
            )
        # La numeración es por punto de venta y por tipo: A 0001-1 y B 0001-1 son facturas distintas.
        duplicate = Expense.query.filter(
            Expense.issuer_cuit == issuer_cuit,
            Expense.invoice_number == invoice_number,
            Expense.status != EXPENSE_REJECTED,
            or_(Expense.invoice_type == invoice_type, Expense.invoice_type.is_(None)),
        ).first()
        if duplicate:
            return _error(
                "duplicate_invoice",
                f"Esa factura ya está cargada (gasto #{duplicate.id}).",
                409,
            )
    else:
        if not has_upload:
            return _error("receipt_required", "Adjuntá la foto del comprobante.")
        try:
            image_bytes = compress_receipt(upload.read())
        except ReceiptError as e:
            return _error("invalid_receipt", str(e))

    # ¿Entra dentro del tope diario?
    needs_approval = False
    if not user.is_admin:
        limit = _get_limit()
        if limit > 0 and _spent_today(today) + amount > limit:
            needs_approval = True

    receipt_path = save_receipt(image_bytes) if image_bytes else None
    expense = Expense(
        loaded_on=today,
        spent_at=spent_at,
        amount=amount,
        detail=detail,
        payment_method=method,
        category_id=cat.id if cat else None,
        cost_type=cost_type,
        amount_pending=False,
        receipt_kind=kind,
        invoice_number=invoice_number,
        issuer_cuit=issuer_cuit,
        invoice_type=invoice_type,
        net_amount=net_amount,
        iva_rate=iva_rate,
        iva_amount=iva_amount,
        iva_withholding=iva_withholding,
        iibb_perception=iibb_perception,
        receipt_path=receipt_path,
        status=EXPENSE_PENDING if needs_approval else EXPENSE_APPROVED,
        over_limit=needs_approval,
        created_by_user_id=user.id,
    )
    db.session.add(expense)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        delete_receipt(receipt_path)
        raise

    users = _users_by_id([user.id])
    body = _expense_to_dict(expense, users)
    body["requires_approval"] = needs_approval
    if needs_approval:
        body["message"] = (
            "El gasto supera el tope diario: quedó pendiente de aprobación de un administrador."
        )
    return jsonify(body), 201


@bp.post("/expenses/<int:expense_id>/fulfill")
def fulfill_expense(expense_id: int):
    """Completa el monto de un gasto fijo mensual pendiente."""
    user = current_staff_user()
    expense = db.session.get(Expense, expense_id)
    if not expense:
        return _error("not_found", "Gasto no encontrado.", 404)
    if not expense.amount_pending:
        return _error("not_pending_amount", "Este gasto ya tiene monto cargado.", 409)

    data = request.get_json(silent=True) or {}
    today = today_local()
    amount = _parse_amount(data.get("amount"))
    if amount is None:
        return _error("invalid_amount", "Ingresá un monto válido mayor a cero.")

    spent_at = _parse_date(data.get("spent_at"), expense.spent_at)
    if spent_at is None:
        return _error("invalid_spent_at", "La fecha del gasto no es válida.")
    if spent_at > today:
        return _error("future_date", "La fecha del gasto no puede ser futura.")
    # Mantener el stub en el mismo mes calendario.
    if (spent_at.year, spent_at.month) != (expense.spent_at.year, expense.spent_at.month):
        return _error(
            "month_mismatch",
            "La fecha debe pertenecer al mismo mes del gasto fijo pendiente.",
        )
    if not user.is_admin and (today - spent_at).days > OPERATOR_MAX_BACKDATE_DAYS:
        return _error(
            "date_too_old",
            f"Solo podés cargar gastos de los últimos {OPERATOR_MAX_BACKDATE_DAYS} días. Pedile a un administrador que lo cargue.",
        )

    locked = _locking_close(spent_at)
    if locked:
        return _locked_error(spent_at, locked)

    method = str(data.get("payment_method") or expense.payment_method or "CASH").strip().upper()
    if method not in EXPENSE_METHODS:
        return _error("invalid_method", "Medio de pago inválido.")

    if data.get("detail") not in (None, ""):
        detail = str(data.get("detail") or "").strip()
        if len(detail) < 3:
            return _error("detail_required", "Escribí el detalle del gasto.")
        if len(detail) > 500:
            return _error("detail_too_long", "El detalle no puede superar los 500 caracteres.")
        expense.detail = detail

    needs_approval = False
    if not user.is_admin:
        limit = _get_limit()
        if limit > 0 and _spent_today(today) + amount > limit:
            needs_approval = True

    expense.amount = amount
    expense.spent_at = spent_at
    expense.loaded_on = today
    expense.payment_method = method
    expense.amount_pending = False
    expense.created_by_user_id = expense.created_by_user_id or user.id
    expense.status = EXPENSE_PENDING if needs_approval else EXPENSE_APPROVED
    expense.over_limit = needs_approval
    if needs_approval:
        expense.decided_by_user_id = None
        expense.decided_at = None
        expense.decision_note = None
    db.session.commit()

    users = _users_by_id([expense.created_by_user_id, expense.decided_by_user_id])
    body = _expense_to_dict(expense, users)
    body["requires_approval"] = needs_approval
    if needs_approval:
        body["message"] = (
            "El gasto supera el tope diario: quedó pendiente de aprobación de un administrador."
        )
    return jsonify(body)


@bp.get("/expenses/<int:expense_id>/receipt")
def get_receipt(expense_id: int):
    expense = db.session.get(Expense, expense_id)
    if not expense or not expense.receipt_path:
        return _error("not_found", "Este gasto no tiene imagen de comprobante.", 404)
    path = resolve_receipt(expense.receipt_path)
    if path is None:
        return _error("file_missing", "No se encontró el archivo del comprobante.", 404)
    resp = send_file(path, mimetype="image/webp", conditional=True, max_age=0)
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def _decide(expense_id: int, approve: bool):
    user = current_staff_user()
    expense = db.session.get(Expense, expense_id)
    if not expense:
        return _error("not_found", "Gasto no encontrado.", 404)
    if expense.amount_pending:
        return _error("amount_pending", "Primero cargá el monto de este gasto fijo.", 409)
    if expense.status != EXPENSE_PENDING:
        return _error("not_pending", "Este gasto ya fue resuelto.", 409)
    locked = _locking_close(expense.spent_at)
    if locked:
        return _locked_error(expense.spent_at, locked)

    note = str((request.get_json(silent=True) or {}).get("note") or "").strip()
    if not approve and len(note) < 3:
        return _error("note_required", "Indicá el motivo del rechazo.")
    if len(note) > 255:
        return _error("note_too_long", "El motivo no puede superar los 255 caracteres.")

    expense.status = EXPENSE_APPROVED if approve else EXPENSE_REJECTED
    expense.decided_by_user_id = user.id
    expense.decided_at = datetime.utcnow()
    expense.decision_note = note or None
    db.session.commit()
    users = _users_by_id([expense.created_by_user_id, expense.decided_by_user_id])
    return jsonify(_expense_to_dict(expense, users))


@bp.post("/expenses/<int:expense_id>/approve")
def approve_expense(expense_id: int):
    return _decide(expense_id, True)


@bp.post("/expenses/<int:expense_id>/reject")
def reject_expense(expense_id: int):
    return _decide(expense_id, False)


@bp.delete("/expenses/<int:expense_id>")
def delete_expense(expense_id: int):
    expense = db.session.get(Expense, expense_id)
    if not expense:
        return _error("not_found", "Gasto no encontrado.", 404)
    locked = _locking_close(expense.spent_at)
    if locked:
        return _locked_error(expense.spent_at, locked)
    path = expense.receipt_path
    db.session.delete(expense)
    db.session.commit()
    delete_receipt(path)
    return jsonify({"status": "ok"})


# ─────────────────────────────────────────────
# Ingresos manuales
# ─────────────────────────────────────────────


@bp.get("/incomes")
def list_incomes():
    d_from, d_to, err = _range_from_args(default_today=False)
    if err:
        return err
    q = ManualIncome.query
    if d_from:
        q = q.filter(ManualIncome.received_at >= d_from)
    if d_to:
        q = q.filter(ManualIncome.received_at <= d_to)
    rows = q.order_by(ManualIncome.received_at.desc(), ManualIncome.id.desc()).limit(500).all()
    users = _users_by_id([r.created_by_user_id for r in rows])
    return jsonify({"items": [_income_to_dict(r, users) for r in rows]})


@bp.post("/incomes")
def create_income():
    user = current_staff_user()
    data = request.get_json(silent=True) or {}
    today = today_local()

    detail = str(data.get("detail") or "").strip()
    if len(detail) < 3:
        return _error("detail_required", "Escribí el detalle del ingreso.")
    if len(detail) > 500:
        return _error("detail_too_long", "El detalle no puede superar los 500 caracteres.")
    amount = _parse_amount(data.get("amount"))
    if amount is None:
        return _error("invalid_amount", "Ingresá un monto válido mayor a cero.")
    received_at = _parse_date(data.get("received_at"), today)
    if received_at is None:
        return _error("invalid_received_at", "La fecha del ingreso no es válida.")
    if received_at > today:
        return _error("future_date", "La fecha del ingreso no puede ser futura.")
    locked = _locking_close(received_at)
    if locked:
        return _locked_error(received_at, locked)
    method = str(data.get("method") or "CASH").strip().upper()
    if method not in INCOME_METHODS:
        return _error("invalid_method", "Medio de pago inválido.")

    cat, _, cat_err = _resolve_category(data.get("category_id"), CAT_INCOME)
    if cat_err:
        return cat_err

    income = ManualIncome(
        received_at=received_at,
        amount=amount,
        method=method,
        detail=detail,
        category_id=cat.id if cat else None,
        cost_type=None,
        created_by_user_id=user.id,
    )
    db.session.add(income)
    db.session.commit()
    return jsonify(_income_to_dict(income, _users_by_id([user.id]))), 201


@bp.delete("/incomes/<int:income_id>")
def delete_income(income_id: int):
    income = db.session.get(ManualIncome, income_id)
    if not income:
        return _error("not_found", "Ingreso no encontrado.", 404)
    locked = _locking_close(income.received_at)
    if locked:
        return _locked_error(income.received_at, locked)
    db.session.delete(income)
    db.session.commit()
    return jsonify({"status": "ok"})


# ─────────────────────────────────────────────
# Rendición
# ─────────────────────────────────────────────


def _norm_method(value) -> str:
    return str(value or "").strip().upper() or "OTHER"


def _payment_sums(d_from: date, d_to: date) -> dict[str, Decimal]:
    rows = (
        db.session.query(Payment.method, func.coalesce(func.sum(Payment.amount), 0))
        .filter(Payment.paid_at >= d_from, Payment.paid_at <= d_to)
        .group_by(Payment.method)
        .all()
    )
    out: dict[str, Decimal] = defaultdict(Decimal)
    for method, total in rows:
        out[_norm_method(method)] += Decimal(total or 0)
    return out


@bp.get("/summary")
def summary():
    """Totales del período por medio de pago. La rendición usa solo el bloque `cash`."""
    d_from, d_to, err = _range_from_args()
    if err:
        return err

    payments = _payment_sums(d_from, d_to)

    manual: dict[str, Decimal] = defaultdict(Decimal)
    for method, total in (
        db.session.query(ManualIncome.method, func.coalesce(func.sum(ManualIncome.amount), 0))
        .filter(ManualIncome.received_at >= d_from, ManualIncome.received_at <= d_to)
        .group_by(ManualIncome.method)
        .all()
    ):
        manual[_norm_method(method)] += Decimal(total or 0)

    expenses: dict[str, Decimal] = defaultdict(Decimal)
    for method, total in (
        db.session.query(Expense.payment_method, func.coalesce(func.sum(Expense.amount), 0))
        .filter(
            Expense.spent_at >= d_from,
            Expense.spent_at <= d_to,
            Expense.status == EXPENSE_APPROVED,
            Expense.amount_pending.is_(False),
        )
        .group_by(Expense.payment_method)
        .all()
    ):
        expenses[_norm_method(method)] += Decimal(total or 0)

    pending_count, pending_total = (
        db.session.query(func.count(Expense.id), func.coalesce(func.sum(Expense.amount), 0))
        .filter(
            Expense.spent_at >= d_from,
            Expense.spent_at <= d_to,
            Expense.status == EXPENSE_PENDING,
            Expense.amount_pending.is_(False),
        )
        .one()
    )
    amount_pending_count = (
        Expense.query.filter(
            Expense.spent_at >= d_from,
            Expense.spent_at <= d_to,
            Expense.amount_pending.is_(True),
        ).count()
    )

    methods = sorted(set(payments) | set(manual) | set(expenses) | {"CASH"})
    by_method = [
        {
            "method": m,
            "payments": _money(payments.get(m)),
            "manual_incomes": _money(manual.get(m)),
            "incomes": _money(payments.get(m, 0) + manual.get(m, 0)),
            "expenses": _money(expenses.get(m)),
        }
        for m in methods
    ]
    cash_in = payments.get("CASH", Decimal(0)) + manual.get("CASH", Decimal(0))
    cash_out = expenses.get("CASH", Decimal(0))
    return jsonify(
        {
            "from": d_from.isoformat(),
            "to": d_to.isoformat(),
            "cash": {
                "payments": _money(payments.get("CASH")),
                "manual_incomes": _money(manual.get("CASH")),
                "incomes": _money(cash_in),
                "expenses": _money(cash_out),
                "to_render": _money(cash_in - cash_out),
            },
            "by_method": by_method,
            "pending": {"count": int(pending_count or 0), "total": _money(pending_total)},
            "amount_pending_count": int(amount_pending_count or 0),
            "closes": [
                {
                    "id": c.id,
                    "from_date": c.from_date.isoformat(),
                    "to_date": c.to_date.isoformat(),
                    "status": c.status,
                }
                for c in CashClose.query.filter(
                    CashClose.status.in_([CLOSE_PENDING, CLOSE_APPROVED]),
                    CashClose.from_date <= d_to,
                    CashClose.to_date >= d_from,
                )
                .order_by(CashClose.from_date)
                .all()
            ],
        }
    )


@bp.get("/movements")
def movements():
    """Libro del período: pagos, ingresos manuales y gastos (aprobados y pendientes)."""
    d_from, d_to, err = _range_from_args()
    if err:
        return err
    cash_only = str(request.args.get("cash_only") or "").lower() in ("1", "true", "yes")

    rows: list[dict] = []

    pay_q = (
        db.session.query(Payment, Client)
        .join(Client, Client.id == Payment.client_id)
        .filter(Payment.paid_at >= d_from, Payment.paid_at <= d_to)
    )
    if cash_only:
        pay_q = pay_q.filter(func.upper(Payment.method) == "CASH")
    pay_rows = pay_q.order_by(Payment.paid_at.desc(), Payment.id.desc()).limit(2000).all()

    inc_q = ManualIncome.query.filter(ManualIncome.received_at >= d_from, ManualIncome.received_at <= d_to)
    if cash_only:
        inc_q = inc_q.filter(func.upper(ManualIncome.method) == "CASH")
    inc_rows = inc_q.order_by(ManualIncome.id.desc()).limit(2000).all()

    exp_q = Expense.query.filter(
        Expense.spent_at >= d_from,
        Expense.spent_at <= d_to,
        Expense.status != EXPENSE_REJECTED,
        Expense.amount_pending.is_(False),
    )
    if cash_only:
        exp_q = exp_q.filter(Expense.payment_method == "CASH")
    exp_rows = exp_q.order_by(Expense.id.desc()).limit(2000).all()

    users = _users_by_id(
        [p.created_by_user_id for p, _ in pay_rows]
        + [i.created_by_user_id for i in inc_rows]
        + [e.created_by_user_id for e in exp_rows]
    )

    for p, c in pay_rows:
        u = users.get(int(p.created_by_user_id)) if p.created_by_user_id else None
        rows.append(
            {
                "kind": "PAYMENT",
                "id": p.id,
                "date": p.paid_at.isoformat() if p.paid_at else None,
                "type": "INCOME",
                "amount": _money(p.amount),
                "method": _norm_method(p.method),
                "description": f"Cobro · {c.full_name}",
                "client_id": c.id,
                "user": u.username if u else None,
                "status": None,
            }
        )
    for i in inc_rows:
        u = users.get(int(i.created_by_user_id)) if i.created_by_user_id else None
        rows.append(
            {
                "kind": "MANUAL_INCOME",
                "id": i.id,
                "date": i.received_at.isoformat(),
                "type": "INCOME",
                "amount": _money(i.amount),
                "method": _norm_method(i.method),
                "description": i.detail,
                "client_id": None,
                "user": u.username if u else None,
                "status": None,
            }
        )
    for e in exp_rows:
        u = users.get(int(e.created_by_user_id)) if e.created_by_user_id else None
        ref = (
            f" · Factura {e.invoice_number} (CUIT {format_cuit(e.issuer_cuit)})"
            if e.receipt_kind == RECEIPT_INVOICE
            else ""
        )
        rows.append(
            {
                "kind": "EXPENSE",
                "id": e.id,
                "date": e.spent_at.isoformat(),
                "type": "EXPENSE",
                "amount": _money(e.amount),
                "method": _norm_method(e.payment_method),
                "description": f"{e.detail}{ref}",
                "client_id": None,
                "user": u.username if u else None,
                "status": e.status,
            }
        )

    rows.sort(key=lambda r: (r["date"] or "", r["id"]), reverse=True)
    return jsonify({"items": rows[:2000], "from": d_from.isoformat(), "to": d_to.isoformat()})


# ─────────────────────────────────────────────
# Rendiciones (cierres de caja): las presenta un operador y las aprueba un administrador
# ─────────────────────────────────────────────


def _cash_totals(d_from: date, d_to: date) -> dict[str, Decimal]:
    """Efectivo del período: cobros + ingresos manuales − gastos aprobados."""
    pay = (
        db.session.query(func.coalesce(func.sum(Payment.amount), 0))
        .filter(Payment.paid_at >= d_from, Payment.paid_at <= d_to, func.upper(Payment.method) == "CASH")
        .scalar()
    )
    man = (
        db.session.query(func.coalesce(func.sum(ManualIncome.amount), 0))
        .filter(
            ManualIncome.received_at >= d_from,
            ManualIncome.received_at <= d_to,
            func.upper(ManualIncome.method) == "CASH",
        )
        .scalar()
    )
    exp = (
        db.session.query(func.coalesce(func.sum(Expense.amount), 0))
        .filter(
            Expense.spent_at >= d_from,
            Expense.spent_at <= d_to,
            Expense.status == EXPENSE_APPROVED,
            Expense.amount_pending.is_(False),
            Expense.payment_method == "CASH",
        )
        .scalar()
    )
    pay, man, exp = Decimal(pay or 0), Decimal(man or 0), Decimal(exp or 0)
    return {"payments": pay, "manual": man, "expenses": exp, "to_render": pay + man - exp}


def _close_to_dict(c: CashClose, users: dict[int, User]) -> dict:
    current = None
    if c.status != CLOSE_REJECTED:
        current = _cash_totals(c.from_date, c.to_date)["to_render"]
    return {
        "id": c.id,
        "created_at": iso_utc(c.created_at),
        "from_date": c.from_date.isoformat(),
        "to_date": c.to_date.isoformat(),
        "cash_payments": _money(c.cash_payments),
        "cash_manual_incomes": _money(c.cash_manual_incomes),
        "cash_expenses": _money(c.cash_expenses),
        "to_render": _money(c.to_render),
        "counted_amount": _money(c.counted_amount),
        "difference": _money(c.difference),
        "note": c.note,
        "status": c.status,
        "created_by": _user_ref(users, c.created_by_user_id),
        "decided_by": _user_ref(users, c.decided_by_user_id),
        "decided_at": iso_utc(c.decided_at),
        "decision_note": c.decision_note,
        # Si después de presentar entró un cobro en efectivo con fecha del período, lo esperado cambió.
        "current_to_render": _money(current) if current is not None else None,
        "changed_since": current is not None and Decimal(current) != Decimal(c.to_render or 0),
    }


def _fill_close_totals(c: CashClose) -> None:
    t = _cash_totals(c.from_date, c.to_date)
    c.cash_payments = t["payments"]
    c.cash_manual_incomes = t["manual"]
    c.cash_expenses = t["expenses"]
    c.to_render = t["to_render"]
    c.difference = Decimal(c.counted_amount or 0) - t["to_render"]


@bp.get("/closes")
def list_closes():
    q = CashClose.query
    status = (request.args.get("status") or "").strip().upper()
    if status:
        if status not in CLOSE_STATUSES:
            return _error("invalid_status", "Estado inválido.")
        q = q.filter(CashClose.status == status)
    limit = max(1, min(request.args.get("limit", 50, type=int) or 50, 200))
    offset = max(0, request.args.get("offset", 0, type=int) or 0)
    total = q.order_by(None).count()
    rows = q.order_by(CashClose.to_date.desc(), CashClose.id.desc()).offset(offset).limit(limit).all()
    users = _users_by_id([r.created_by_user_id for r in rows] + [r.decided_by_user_id for r in rows])
    return jsonify(
        {
            "items": [_close_to_dict(r, users) for r in rows],
            "total": int(total),
            "pending_count": CashClose.query.filter(CashClose.status == CLOSE_PENDING).count(),
        }
    )


@bp.post("/closes")
def create_close():
    """Presenta la rendición de un período. Un administrador la aprueba (o queda aprobada si la presenta uno)."""
    user = current_staff_user()
    data = request.get_json(silent=True) or {}
    today = today_local()

    d_from = _parse_date(data.get("from"))
    d_to = _parse_date(data.get("to"))
    if d_from is None or d_to is None:
        return _error("invalid_range", "Indicá el período (desde y hasta).")
    if d_from > d_to:
        return _error("invalid_range", "La fecha «desde» no puede ser posterior a «hasta».")
    if d_to > today:
        return _error("future_date", "No se puede rendir un período que todavía no terminó.")
    if (d_to - d_from).days > MAX_RANGE_DAYS:
        return _error("range_too_large", "El rango no puede superar un año.")

    overlap = CashClose.query.filter(
        CashClose.status.in_([CLOSE_PENDING, CLOSE_APPROVED]),
        CashClose.from_date <= d_to,
        CashClose.to_date >= d_from,
    ).first()
    if overlap:
        return _error(
            "overlap",
            f"El período se superpone con la rendición #{overlap.id} "
            f"({overlap.from_date.strftime('%d/%m/%Y')} al {overlap.to_date.strftime('%d/%m/%Y')}).",
            409,
        )

    pending = Expense.query.filter(
        Expense.status == EXPENSE_PENDING, Expense.spent_at >= d_from, Expense.spent_at <= d_to
    ).count()
    if pending:
        return _error(
            "pending_expenses",
            f"Hay {pending} gasto(s) pendientes de aprobación en el período. Resolvelos antes de rendir.",
            409,
        )

    raw_counted = data.get("counted_amount")
    try:
        counted = Decimal(str(raw_counted).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        counted = None
    if counted is None or not counted.is_finite() or counted < 0 or counted > MAX_AMOUNT:
        return _error("invalid_counted", "Ingresá el efectivo contado (0 o más).")
    counted = counted.quantize(Decimal("0.01"))

    note = str(data.get("note") or "").strip()
    if len(note) > 500:
        return _error("note_too_long", "La nota no puede superar los 500 caracteres.")

    close = CashClose(
        from_date=d_from,
        to_date=d_to,
        counted_amount=counted,
        note=note or None,
        status=CLOSE_PENDING,
        created_by_user_id=user.id,
    )
    _fill_close_totals(close)
    if user.is_admin:
        close.status = CLOSE_APPROVED
        close.decided_by_user_id = user.id
        close.decided_at = datetime.utcnow()
    db.session.add(close)
    db.session.commit()
    users = _users_by_id([close.created_by_user_id, close.decided_by_user_id])
    body = _close_to_dict(close, users)
    body["requires_approval"] = close.status == CLOSE_PENDING
    return jsonify(body), 201


def _decide_close(close_id: int, approve: bool):
    user = current_staff_user()
    close = db.session.get(CashClose, close_id)
    if not close:
        return _error("not_found", "Rendición no encontrada.", 404)
    if close.status != CLOSE_PENDING:
        return _error("not_pending", "Esta rendición ya fue resuelta.", 409)

    note = str((request.get_json(silent=True) or {}).get("note") or "").strip()
    if not approve and len(note) < 3:
        return _error("note_required", "Indicá el motivo del rechazo.")
    if len(note) > 255:
        return _error("note_too_long", "El motivo no puede superar los 255 caracteres.")

    if approve:
        pending = Expense.query.filter(
            Expense.status == EXPENSE_PENDING,
            Expense.spent_at >= close.from_date,
            Expense.spent_at <= close.to_date,
        ).count()
        if pending:
            return _error("pending_expenses", f"Hay {pending} gasto(s) pendientes en el período.", 409)
        _fill_close_totals(close)  # cifras definitivas al momento de aprobar

    close.status = CLOSE_APPROVED if approve else CLOSE_REJECTED
    close.decided_by_user_id = user.id
    close.decided_at = datetime.utcnow()
    close.decision_note = note or None
    db.session.commit()
    users = _users_by_id([close.created_by_user_id, close.decided_by_user_id])
    return jsonify(_close_to_dict(close, users))


@bp.post("/closes/<int:close_id>/approve")
def approve_close(close_id: int):
    return _decide_close(close_id, True)


@bp.post("/closes/<int:close_id>/reject")
def reject_close(close_id: int):
    return _decide_close(close_id, False)


@bp.delete("/closes/<int:close_id>")
def reopen_close(close_id: int):
    """Reabre (elimina) una rendición para poder corregir el período. Solo administradores."""
    close = db.session.get(CashClose, close_id)
    if not close:
        return _error("not_found", "Rendición no encontrada.", 404)
    db.session.delete(close)
    db.session.commit()
    return jsonify({"status": "ok"})
