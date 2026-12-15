from datetime import date, timedelta
from decimal import Decimal

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from ..extensions import db
from ..logging_utils import slog
from ..models.client import Client
from ..models.connection import Connection
from ..models.invoice import Invoice
from ..models.plan import Plan
from ..models.setting import Setting
from ..models.billing_run import BillingRun
from ..timezone import iso_utc, today_local
from ..billing.engine import _issue_auto_invoice, invoice_type_for_client

bp = Blueprint("billing", __name__, url_prefix="/api/billing")


def _get_setting(key: str, default=None):
    s = Setting.query.get(key)
    return s.value if s else default


def _issuer():
    return {
        "cuit": _get_setting("issuer.cuit", "30716906333"),
        "point_of_sale": int(_get_setting("issuer.point_of_sale", "2")),
    }


def _plan_price(profile: str) -> Decimal:
    """Precio final del plan (IVA incluido), desde la tabla `plans`."""
    plan = Plan.query.filter_by(profile=profile).first()
    if not plan:
        raise KeyError(f"Plan no encontrado para profile '{profile}'")
    return Decimal(str(plan.price_with_iva))


@bp.get("/status")
@jwt_required(optional=True)
def billing_status():
    """Estado de facturación del período (por defecto: mes actual, por issue_date)."""
    import calendar

    try:
        global_day = max(1, min(28, int(_get_setting("billing.global_day", "1"))))
    except (ValueError, TypeError):
        global_day = 1
    due_days = int(_get_setting("billing.due_days", "10") or "10")
    overrides = Connection.query.filter(Connection.billing_day.isnot(None)).count()

    today = today_local()
    from_raw = (request.args.get("from") or "").strip()
    to_raw = (request.args.get("to") or "").strip()
    period_raw = (request.args.get("period") or "").strip()

    if from_raw or to_raw:
        try:
            period_start = date.fromisoformat(from_raw) if from_raw else date(today.year, today.month, 1)
            period_end = (
                date.fromisoformat(to_raw)
                if to_raw
                else date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
            )
        except ValueError:
            return jsonify({"error": "invalid_period", "message": "Fechas inválidas (YYYY-MM-DD)."}), 400
        if period_end < period_start:
            return jsonify({"error": "invalid_period", "message": "La fecha hasta no puede ser anterior a desde."}), 400
        year, month = period_start.year, period_start.month
    else:
        year, month = today.year, today.month
        if period_raw:
            try:
                y_str, m_str = period_raw.split("-", 1)
                year, month = int(y_str), int(m_str)
                if month < 1 or month > 12:
                    raise ValueError("bad month")
            except (TypeError, ValueError):
                return jsonify({"error": "invalid_period", "message": "Usá período YYYY-MM."}), 400
        period_start = date(year, month, 1)
        period_end = date(year, month, calendar.monthrange(year, month)[1])

    base_inv = (
        Invoice.query.filter(Invoice.is_deleted.is_(False), Invoice.status != "VOID")
        .filter(Invoice.issue_date >= period_start)
        .filter(Invoice.issue_date <= period_end)
    )
    invoices_x = base_inv.filter(Invoice.invoice_type == "X").count()
    invoices_fiscal = base_inv.filter(Invoice.invoice_type.in_(("A", "B"))).count()
    invoices_total = invoices_x + invoices_fiscal
    # Pagadas: estado PAID o emitidas con saldo cubierto
    invoices_paid = base_inv.filter(
        db.or_(
            Invoice.status == "PAID",
            db.and_(Invoice.status == "ISSUED", Invoice.paid_total >= Invoice.total, Invoice.total > 0),
        )
    ).count()
    invoices_pending = base_inv.filter(
        Invoice.status == "ISSUED",
        Invoice.paid_total < Invoice.total,
    ).count()

    last_run = BillingRun.query.order_by(BillingRun.created_at.desc()).first()
    last_run_data = None
    if last_run:
        last_run_data = {
            "id": last_run.id,
            "billing_date": str(last_run.billing_date),
            "trigger": last_run.trigger,
            "status": last_run.status,
            "invoices_created": last_run.invoices_created,
            "invoices_skipped": last_run.invoices_skipped,
            "errors_count": last_run.errors_count,
            "created_at": iso_utc(last_run.created_at),
        }

    return jsonify({
        "mode": "HYBRID",
        "global_day": global_day,
        "due_days": due_days,
        "billing_day_overrides": overrides,
        "period": f"{year:04d}-{month:02d}",
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "invoices_total": invoices_total,
        "invoices_x": invoices_x,
        "invoices_fiscal": invoices_fiscal,
        "invoices_paid": invoices_paid,
        "invoices_pending": invoices_pending,
        "last_run": last_run_data,
    })


@bp.post("/generate")
@jwt_required(optional=True)
def generate_monthly_invoices():
    """
    Genera facturas para conexiones ACTIVE.

    - Recibos X: siempre se emiten (no quedan en borrador).
    - A/B: borrador salvo `issue: true` (emite con CAE si ARCA está activo).

    Body opcional:
    {
      "issue": true,           // también emitir A/B (X siempre se emite)
      "issue_date": "2026-01-31"
    }
    """
    data = request.get_json(silent=True) or {}
    issue = bool(data.get("issue", False))
    issue_date = date.fromisoformat(data["issue_date"]) if data.get("issue_date") else today_local()
    due_days = int(_get_setting("billing.due_days", "10") or "10")
    due_date = issue_date + timedelta(days=due_days)

    issuer = _issuer()

    slog(
        module="BILLING",
        action="GENERATE_START",
        message=f"Inicio de generación de facturas para {issue_date.isoformat()}",
        details={"issue": issue, "issue_date": issue_date.isoformat(), "due_date": due_date.isoformat()},
    )

    created = 0
    skipped = 0
    errors = []

    conns = Connection.query.filter_by(status="ACTIVE").all()
    for x in conns:
        client = db.session.get(Client, x.client_id)
        if not client or not client.is_active:
            skipped += 1
            continue

        try:
            total = _plan_price(x.plan_profile)
        except Exception as e:
            errors.append({"connection_id": x.id, "error": str(e)})
            slog(
                module="BILLING",
                action="GENERATE_ERROR",
                message=f"Error al obtener precio para conexión #{x.id} (profile={x.plan_profile}): {e}",
                level="ERROR",
                details={"connection_id": x.id, "profile": x.plan_profile, "error": str(e)},
                ref_id=x.id,
                ref_type="connection",
            )
            continue

        plan = Plan.query.filter_by(profile=x.plan_profile).first()
        description = f"Servicio Internet - {plan.name}" if plan else f"Servicio Internet ({x.plan_profile})"

        itype = invoice_type_for_client(client)
        inv = Invoice(
            client_id=client.id,
            connection_id=x.id,
            invoice_type=itype,
            issuer_cuit=str(issuer["cuit"]),
            point_of_sale=int(issuer["point_of_sale"]),
            iva_condition=client.iva_condition,
            issue_date=issue_date,
            due_date=due_date,
            total=total,
            status="DRAFT",
            description=description,
        )
        db.session.add(inv)
        db.session.flush()
        # X siempre emitido; A/B solo si se pidió emitir directo.
        if issue or itype == "X":
            try:
                _issue_auto_invoice(inv, client)
            except Exception as e:
                errors.append({"connection_id": x.id, "error": str(e)})
                db.session.rollback()
                continue
        created += 1

    db.session.commit()

    slog(
        module="BILLING",
        action="GENERATE_COMPLETE",
        message=f"Generación completada: {created} creadas, {skipped} omitidas, {len(errors)} errores",
        details={
            "created": created,
            "skipped": skipped,
            "errors_count": len(errors),
            "issue_date": issue_date.isoformat(),
            "due_date": due_date.isoformat(),
        },
    )

    return jsonify({"created": created, "skipped": skipped, "errors": errors})


@bp.post("/update-services")
@jwt_required(optional=True)
def update_service_status():
    """
    Actualiza el estado de todos los servicios según deuda vencida.
    Corta los que deben y restaura los que ya pagaron.
    """
    data = request.get_json(silent=True) or {}
    cut_profile = data.get("cut_profile")

    slog(
        module="BILLING",
        action="UPDATE_SERVICES_START",
        message="Inicio de actualización de estado de servicios (manual)",
    )

    from ..billing.service_status import update_all_services
    result = update_all_services(cut_profile=cut_profile)

    slog(
        module="BILLING",
        action="UPDATE_SERVICES_COMPLETE",
        message=f"Actualización completada: {len(result.get('cut', []))} cortadas, {len(result.get('restored', []))} restauradas",
        details={
            "cut": result.get("cut", []),
            "restored": result.get("restored", []),
            "mt_errors": result.get("mt_errors", []),
        },
    )

    return jsonify(result)

