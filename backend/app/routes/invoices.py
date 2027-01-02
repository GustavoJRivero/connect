import logging
import smtplib
from decimal import Decimal, InvalidOperation
from datetime import date, datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from email import encoders

from flask import Blueprint, jsonify, request, make_response
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func

from ..extensions import db
from ..models.invoice import Invoice
from ..models.client import Client
from ..models.client_credit import ClientCreditMovement
from ..models.payment import Payment, PaymentAllocation
from ..models.setting import Setting
from ..models.user import User
from ..afip.wsfe import AfipWsfeClient, AfipIntegrationError
from ..afip.util import client_doc_for_afip, IVA_CONDITION_LABELS, invoice_type_for_iva_condition
from ..logging_utils import slog
from ..timezone import iso_utc, today_local

logger = logging.getLogger(__name__)

bp = Blueprint("invoices", __name__, url_prefix="/api/invoices")


def _get_setting(key: str, default=None):
    s = Setting.query.get(key)
    return s.value if s else default


def _set_setting(key: str, value: str) -> None:
    s = Setting.query.get(key)
    if s:
        s.value = value
    else:
        s = Setting(key=key, value=value)
        db.session.add(s)
    db.session.commit()


def _issuer():
    return {
        "cuit": _get_setting("issuer.cuit", "30716906333"),
        "point_of_sale": int(_get_setting("issuer.point_of_sale", "2")),
    }


def _as_bool(v, default: bool = False) -> bool:
    if v is None:
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _afip_config() -> dict:
    """
    Config AFIP preferentemente desde settings (solapa Configuración),
    con fallback a variables de entorno para no romper instalaciones previas.
    """
    from flask import current_app

    return {
        "enabled": _as_bool(_get_setting("afip.enabled", "false")),
        "env": (_get_setting("afip.env", None) or current_app.config.get("AFIP_ENV") or "HOMOLOGACION"),
        "cuit": (_get_setting("afip.cuit", None) or current_app.config.get("AFIP_CUIT") or ""),
        "cert_path": (_get_setting("afip.cert_path", None) or current_app.config.get("AFIP_CERT_PATH") or ""),
        "key_path": (_get_setting("afip.key_path", None) or current_app.config.get("AFIP_KEY_PATH") or ""),
        "cert_pem": (_get_setting("afip.cert_pem", None) or ""),
        "key_pem": (_get_setting("afip.key_pem", None) or ""),
        "iva_percent_default": (_get_setting("afip.iva_percent_default", "21") or "21"),
    }


# Alias local: la lógica vive en app.afip.util para poder reutilizarla
# también desde la generación del PDF (QR AFIP).
_client_doc_for_afip = client_doc_for_afip


def _next_cbte_number(*, point_of_sale: int, invoice_type: str) -> int:
    """
    Numeración interna simple por PV + tipo (A/B/X).
    Luego esto se reemplaza por el último número real consultado a AFIP.
    """
    key = f"invoice.next.{point_of_sale}.{invoice_type}"
    current = int(_get_setting(key, "1"))
    db.session.merge(Setting(key=key, value=str(current + 1)))
    return current


def _payment_status(x: Invoice) -> str:
    """
    Estado "de cobranza" calculado para UI.
    """
    if x.status == "PAID":
        return "PAID"
    if x.status == "VOID":
        return "VOID"
    if x.status == "DRAFT":
        return "DRAFT"
    if x.status == "ISSUED":
        try:
            total = Decimal(str(x.total))
            paid = Decimal(str(x.paid_total))
        except Exception:
            total = Decimal("0")
            paid = Decimal("0")
        if paid >= total and total > 0:
            return "PAID"
        if x.due_date and x.due_date < today_local():
            return "OVERDUE"
        return "UNPAID"
    return x.status


def unpaid_invoice_counts(client_ids) -> dict[int, int]:
    """Cantidad de facturas emitidas con saldo pendiente por cliente."""
    ids = {int(x) for x in client_ids if x is not None}
    if not ids:
        return {}
    rows = (
        db.session.query(Invoice.client_id, func.count(Invoice.id))
        .filter(Invoice.client_id.in_(ids))
        .filter(Invoice.is_deleted.is_(False))
        .filter(Invoice.status == "ISSUED")
        .filter(Invoice.total > Invoice.paid_total)
        .group_by(Invoice.client_id)
        .all()
    )
    return {int(cid): int(n or 0) for cid, n in rows}


def payment_methods_by_invoice(invoice_ids: list[int]) -> dict[int, list[str]]:
    """Medios de pago (sin repetir, en orden de imputación) de cada factura."""
    if not invoice_ids:
        return {}
    rows = (
        db.session.query(PaymentAllocation.invoice_id, Payment.method)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .filter(PaymentAllocation.invoice_id.in_(invoice_ids))
        .order_by(PaymentAllocation.id.asc())
        .all()
    )
    out: dict[int, list[str]] = {}
    for inv_id, method in rows:
        methods = out.setdefault(int(inv_id), [])
        m = (method or "").strip().upper()
        if m and m not in methods:
            methods.append(m)
    credit_rows = (
        db.session.query(ClientCreditMovement.invoice_id)
        .filter(ClientCreditMovement.invoice_id.in_(invoice_ids))
        .filter(ClientCreditMovement.reason == "APPLIED_TO_INVOICE")
        .distinct()
        .all()
    )
    for (inv_id,) in credit_rows:
        methods = out.setdefault(int(inv_id), [])
        if "CREDIT" not in methods:
            methods.append("CREDIT")
    return out


def _invoice_to_dict(x: Invoice, payment_methods: list[str] | None = None) -> dict:
    if payment_methods is None:
        payment_methods = payment_methods_by_invoice([int(x.id)]).get(int(x.id), [])
    u = User.query.get(int(x.deleted_by_user_id)) if getattr(x, "deleted_by_user_id", None) else None
    client = Client.query.get(x.client_id) if x.client_id else None
    return {
        "id": x.id,
        "client_id": x.client_id,
        "client_name": client.full_name if client else None,
        "connection_id": x.connection_id,
        "invoice_type": x.invoice_type,
        "issuer_cuit": x.issuer_cuit,
        "point_of_sale": x.point_of_sale,
        "cbte_number": x.cbte_number,
        "issue_date": x.issue_date.isoformat(),
        "due_date": x.due_date.isoformat() if x.due_date else None,
        "currency": x.currency,
        "total": str(x.total),
        "paid_total": str(x.paid_total),
        "status": x.status,
        "payment_status": _payment_status(x),
        "payment_methods": payment_methods,
        "description": getattr(x, "description", None),
        "notes": getattr(x, "notes", None),
        "is_deleted": bool(getattr(x, "is_deleted", False)),
        "deleted_at": iso_utc(getattr(x, "deleted_at", None)),
        "deleted_by_user_id": getattr(x, "deleted_by_user_id", None),
        "deleted_by": {"id": u.id, "username": u.username} if u else None,
        "cae": x.cae,
        "cae_due_date": x.cae_due_date.isoformat() if x.cae_due_date else None,
        "converted_to_invoice_id": getattr(x, "converted_to_invoice_id", None),
        "net_amount": str(x.net_amount) if getattr(x, "net_amount", None) is not None else None,
        "iva_amount": str(x.iva_amount) if getattr(x, "iva_amount", None) is not None else None,
        "iva_percent": str(x.iva_percent) if getattr(x, "iva_percent", None) is not None else None,
    }


@bp.post("")
@jwt_required(optional=True)
def create_invoice_draft():
    """
    Crea un comprobante X.
    Hasta que se emita la factura fiscal, el comprobante queda como X.

    Body:
    {
      "client_id": 1,
      "connection_id": 10,   // opcional
      "total": "1234.56"
    }
    """
    data = request.get_json(force=True) or {}
    client_id = data.get("client_id")
    if not client_id:
        return jsonify({"error": "client_id_required"}), 400

    # Al crear, el comprobante es X. A/B se definen recién al emitir.
    invoice_type = "X"

    total_raw = data.get("total")
    if total_raw is None:
        return jsonify({"error": "total_required"}), 400

    try:
        total = Decimal(str(total_raw))
    except Exception:
        return jsonify({"error": "invalid_total"}), 400

    client = Client.query.get(int(client_id))
    if not client:
        return jsonify({"error": "client_not_found"}), 404

    issuer = _issuer()

    x = Invoice(
        client_id=int(client_id),
        connection_id=(int(data["connection_id"]) if data.get("connection_id") else None),
        invoice_type=invoice_type,
        issuer_cuit=str(issuer["cuit"]),
        point_of_sale=int(issuer["point_of_sale"]),
        total=total,
        description=(data.get("description") or "").strip() or None,
        notes=(data.get("notes") or "").strip() or None,
        status="DRAFT",
        iva_condition=(client.iva_condition if client else None),
    )

    db.session.add(x)
    db.session.flush()

    # El recibo X no es fiscal: se emite al crear (numeración interna).
    if invoice_type == "X":
        err, err_status = _emit_invoice(x)
        if err:
            db.session.rollback()
            return jsonify(err), err_status

    db.session.commit()
    return jsonify(_invoice_to_dict(x)), 201


def _invoice_type_error(invoice_type: str, client: Client | None) -> tuple[dict, int] | None:
    """Valida el tipo de comprobante contra la Condición frente al IVA del cliente antes de emitir."""
    if invoice_type not in ("A", "B") or client is None:
        return None
    required = invoice_type_for_iva_condition(client.iva_condition)
    if required and required != invoice_type:
        label = IVA_CONDITION_LABELS.get(client.iva_condition, "Consumidor Final")
        return {
            "error": "invoice_type_not_allowed",
            "message": (
                f"{client.full_name} está registrado como {label}: corresponde Factura {required}."
            ),
        }, 400
    return None


def _emit_invoice(x: Invoice, *, invoice_type: str | None = None) -> tuple[dict | None, int]:
    """
    Emite la factura. No hace commit.
    `invoice_type` permite pedir CAE como A/B sin persistir el cambio de letra
    hasta que la emisión fiscal termine bien.
    Devuelve (error, http) o (None, 200).
    """
    invoice_id = int(x.id) if x.id else None
    itype = str(invoice_type or x.invoice_type or "").upper()
    if not x.due_date:
        due_days = int(_get_setting("billing.due_days", "10"))
        x.due_date = today_local() + timedelta(days=due_days)

    afip_cfg = _afip_config()
    should_use_afip = bool(afip_cfg["enabled"]) and itype in ("A", "B")
    client = Client.query.get(x.client_id) if x.client_id else None

    try:
        iva_percent_default = Decimal(str(afip_cfg["iva_percent_default"]))
    except InvalidOperation:
        iva_percent_default = Decimal("21")

    # Congela neto/IVA y la condición de IVA para que el comprobante ya
    # emitido no cambie si el plan o el cliente se editan después.
    if x.net_amount is None or x.iva_amount is None:
        total = Decimal(str(x.total or 0))
        divisor = Decimal("1") + (iva_percent_default / Decimal("100"))
        net_amount = (total / divisor).quantize(Decimal("0.01"))
        x.iva_percent = iva_percent_default
        x.net_amount = net_amount
        x.iva_amount = total - net_amount
    if x.iva_condition is None:
        x.iva_condition = client.iva_condition if client else 5

    if should_use_afip:
        doc_type, doc_number = _client_doc_for_afip(client)

        slog(
            module="AFIP",
            action="INVOICE_REQUEST",
            message=f"Solicitando CAE para factura #{invoice_id} ({itype}) — total={x.total}",
            details={
                "invoice_id": invoice_id,
                "invoice_type": itype,
                "total": str(x.total),
                "point_of_sale": x.point_of_sale,
                "doc_type": doc_type,
                "doc_number": doc_number,
                "env": afip_cfg["env"],
            },
            ref_id=invoice_id,
            ref_type="invoice",
        )
        try:
            afip = AfipWsfeClient(
                env=str(afip_cfg["env"]),
                cuit=str(afip_cfg["cuit"]),
                cert_path=str(afip_cfg["cert_path"]),
                key_path=str(afip_cfg["key_path"]),
                cert_pem=str(afip_cfg.get("cert_pem") or ""),
                key_pem=str(afip_cfg.get("key_pem") or ""),
                db_read=_get_setting,
                db_write=_set_setting,
            )
            issued = afip.issue_invoice(
                point_of_sale=int(x.point_of_sale),
                invoice_type=itype,
                total=Decimal(str(x.total or 0)),
                iva_percent=iva_percent_default,
                issue_date=(x.issue_date or today_local()),
                due_date=x.due_date,
                concept=2,
                doc_type=doc_type,
                doc_number=doc_number,
                iva_condition_receptor=int(x.iva_condition),
            )
            x.invoice_type = itype
            x.cbte_number = int(issued.cbte_number)
            x.cae = str(issued.cae)
            x.cae_due_date = issued.cae_due_date
            x.status = "ISSUED"
            slog(
                module="AFIP",
                action="INVOICE_ISSUED",
                message=f"CAE obtenido para factura #{invoice_id} — cbte={issued.cbte_number} CAE={issued.cae}",
                details={
                    "invoice_id": invoice_id,
                    "cbte_number": issued.cbte_number,
                    "cae": issued.cae,
                    "cae_due_date": issued.cae_due_date.isoformat() if issued.cae_due_date else None,
                    "result": issued.result,
                    "obs": issued.obs,
                },
                ref_id=invoice_id,
                ref_type="invoice",
            )
        except AfipIntegrationError as e:
            slog(
                module="AFIP",
                action="INVOICE_REJECTED",
                level="ERROR",
                message=f"AFIP rechazó factura #{invoice_id}: {e}",
                details={"invoice_id": invoice_id, "error": str(e)},
                ref_id=invoice_id,
                ref_type="invoice",
            )
            return {"error": "afip_issue_failed", "message": str(e)}, 400
        except Exception as e:
            logger.exception("Error inesperado emitiendo factura #%s en AFIP", invoice_id)
            slog(
                module="AFIP",
                action="INVOICE_ERROR",
                level="ERROR",
                message=f"Error inesperado emitiendo factura #{invoice_id}: {e}",
                details={"invoice_id": invoice_id, "error": str(e)},
                ref_id=invoice_id,
                ref_type="invoice",
            )
            return {"error": "afip_issue_failed", "message": str(e)}, 500
    else:
        x.invoice_type = itype
        x.cbte_number = _next_cbte_number(point_of_sale=x.point_of_sale, invoice_type=itype)
        x.status = "ISSUED"

    try:
        from ..portal.notify import notify_invoice_issued
        notify_invoice_issued(x)
    except Exception:
        logger.exception("No se pudo crear el aviso de factura #%s", x.id)
    return None, 200


def _pending_fiscal_issue(x: Invoice) -> bool:
    """A/B sin CAE que todavía se pueden emitir o reintentar."""
    itype = (x.invoice_type or "").upper()
    status = (x.status or "").upper()
    if itype not in ("A", "B") or x.cae:
        return False
    if status == "DRAFT":
        return True
    # Conversión fallida: quedó como A/B emitida/pagada, sin número ni CAE.
    return status in ("ISSUED", "PAID") and x.cbte_number is None


@bp.post("/<int:invoice_id>/issue")
@jwt_required(optional=True)
def issue_invoice(invoice_id: int):
    """
    Emite factura fiscal:
    - Borrador A/B → emite con CAE (si ARCA está habilitado).
    - Recibo X emitido/pagado → lo convierte in-place a Factura A/B según el cliente.
    - A/B ya marcada sin CAE ni número → reintenta la emisión fiscal.
    - Borrador X legado → lo emite como recibo (numeración interna).
    """
    x = Invoice.query.get_or_404(invoice_id)
    if getattr(x, "is_deleted", False):
        return jsonify({"error": "invoice_deleted"}), 409

    itype = (x.invoice_type or "").upper()
    status = (x.status or "").upper()

    # Recibo X ya emitido: "Emitir" = pasar a factura fiscal A/B (mismo id).
    if itype == "X" and status in ("ISSUED", "PAID"):
        if getattr(x, "converted_to_invoice_id", None) or x.cae:
            return jsonify(
                {
                    "error": "already_fiscal",
                    "message": "Este comprobante ya fue convertido o ya tiene CAE.",
                }
            ), 409
        from ..billing.convert_x_to_b import _convert_one_invoice

        try:
            _convert_one_invoice(inv=x, issue=True)
        except Exception as e:
            try:
                db.session.rollback()
            except Exception:
                pass
            return jsonify({"error": "convert_failed", "message": str(e)}), 400
        x = Invoice.query.get(invoice_id)
        return jsonify(_invoice_to_dict(x))

    pending_fiscal = _pending_fiscal_issue(x)
    if not pending_fiscal and status != "DRAFT":
        return jsonify({"error": "invalid_status"}), 409

    type_error = _invoice_type_error(x.invoice_type, Client.query.get(x.client_id))
    if type_error:
        return jsonify(type_error[0]), type_error[1]

    was_paid = status == "PAID"
    err, err_status = _emit_invoice(x)
    if err:
        try:
            db.session.rollback()
        except Exception:
            pass
        return jsonify(err), err_status
    if was_paid and x.status == "ISSUED":
        x.status = "PAID"
    db.session.commit()
    return jsonify(_invoice_to_dict(x))


@bp.post("/convert-x-to-b/preview")
@jwt_required(optional=True)
def convert_x_to_b_preview():
    """Preview del lote: totales con IVA discriminado, agrupado por cliente."""
    data = request.get_json(silent=True) or {}
    ids = data.get("invoice_ids") or []
    if not isinstance(ids, list) or not ids:
        return jsonify({"error": "invoice_ids_required", "message": "Seleccioná al menos un comprobante X."}), 400
    try:
        from ..billing.convert_x_to_b import preview_convert_x_to_b

        return jsonify(preview_convert_x_to_b([int(i) for i in ids]))
    except Exception as e:
        logger.exception("convert-x-to-b preview failed: %s", e)
        return jsonify(
            {
                "error": "preview_failed",
                "message": "No se pudo armar el resumen de facturación. Revisá la selección e intentá de nuevo.",
            }
        ), 400


@bp.post("/convert-x-to-b")
@jwt_required(optional=True)
def convert_x_to_b_enqueue():
    """
    Encola UN job con el lote de X a convertir a factura fiscal (A/B) in-place.
    Cada comprobante mantiene id, concepto y pagos; solo cambia el tipo y se emite CAE.
    """
    data = request.get_json(silent=True) or {}
    ids = data.get("invoice_ids") or []
    if not isinstance(ids, list) or not ids:
        return jsonify({"error": "invoice_ids_required", "message": "Seleccioná al menos un comprobante X."}), 400

    from ..billing.convert_x_to_b import preview_convert_x_to_b
    from ..tasks.queue import JOB_INVOICE_CONVERT_X_TO_B, enqueue_job

    preview = preview_convert_x_to_b([int(i) for i in ids])
    convertible_ids: list[int] = []
    for g in preview.get("groups") or []:
        if g.get("ok"):
            convertible_ids.extend(int(i) for i in (g.get("invoice_ids") or []))

    if not convertible_ids:
        return jsonify(
            {
                "error": "nothing_to_convert",
                "message": "No hay comprobantes X convertibles en la selección.",
                "preview": preview,
            }
        ), 400

    job = enqueue_job(
        job_type=JOB_INVOICE_CONVERT_X_TO_B,
        payload={
            "invoice_ids": convertible_ids,
            "issue": bool(data.get("issue", True)),
        },
    )
    slog(
        module="BILLING",
        action="CONVERT_X_TO_B_ENQUEUED",
        message=f"Lote X→fiscal encolado: {len(convertible_ids)} comprobantes (job #{job.id})",
        details={
            "job_id": int(job.id),
            "invoice_ids": convertible_ids,
            "clients": int((preview.get("totals") or {}).get("clients") or 0),
            "total": (preview.get("totals") or {}).get("total"),
        },
        ref_id=int(job.id),
        ref_type="job",
    )
    return jsonify(
        {
            "job_id": int(job.id),
            "status": job.status,
            "invoice_ids": convertible_ids,
            "preview": preview,
        }
    ), 202


@bp.get("")
@jwt_required(optional=True)
def list_invoices():
    client_id = request.args.get("client_id")
    include_deleted = request.args.get("include_deleted", "false").lower() == "true"
    q = Invoice.query
    if client_id:
        q = q.filter_by(client_id=int(client_id))
    if not include_deleted:
        q = q.filter(Invoice.is_deleted.is_(False))

    invoice_type = (request.args.get("invoice_type") or "").strip().upper()
    if invoice_type:
        q = q.filter(Invoice.invoice_type == invoice_type)

    status = (request.args.get("status") or "").strip().upper()
    if status == "UNPAID":
        q = q.filter(
            Invoice.status == "ISSUED",
            db.or_(Invoice.due_date.is_(None), Invoice.due_date >= today_local()),
        )
    elif status == "OVERDUE":
        q = q.filter(Invoice.status == "ISSUED", Invoice.due_date < today_local())
    elif status in ("DRAFT", "PAID", "VOID"):
        q = q.filter(Invoice.status == status)

    from_raw = (request.args.get("from") or "").strip()
    to_raw = (request.args.get("to") or "").strip()
    if from_raw:
        try:
            q = q.filter(Invoice.issue_date >= date.fromisoformat(from_raw))
        except ValueError:
            return jsonify({"error": "invalid_from", "message": "Fecha desde inválida (YYYY-MM-DD)."}), 400
    if to_raw:
        try:
            q = q.filter(Invoice.issue_date <= date.fromisoformat(to_raw))
        except ValueError:
            return jsonify({"error": "invalid_to", "message": "Fecha hasta inválida (YYYY-MM-DD)."}), 400

    q = q.order_by(Invoice.id.desc())
    # Sin `limit` se mantiene la respuesta como lista (la usa la ficha del cliente).
    if "limit" not in request.args:
        items = q.limit(500).all()
        methods = payment_methods_by_invoice([int(x.id) for x in items])
        return jsonify([_invoice_to_dict(x, methods.get(int(x.id), [])) for x in items])

    limit = max(1, min(request.args.get("limit", 25, type=int), 200))
    offset = max(0, request.args.get("offset", 0, type=int))
    total = q.order_by(None).count()
    items = q.offset(offset).limit(limit).all()
    methods = payment_methods_by_invoice([int(x.id) for x in items])
    return jsonify({"items": [_invoice_to_dict(x, methods.get(int(x.id), [])) for x in items], "total": total})


@bp.get("/afip/status")
@jwt_required(optional=True)
def afip_status():
    cfg = _afip_config()
    masked = {
        "enabled": bool(cfg["enabled"]),
        "env": str(cfg["env"]),
        "cuit": str(cfg["cuit"]),
        "cert_path": str(cfg["cert_path"]),
        "key_path": str(cfg["key_path"]),
        "iva_percent_default": str(cfg["iva_percent_default"]),
    }
    if not cfg["enabled"]:
        return jsonify({
            "status": "disabled",
            "config": masked,
            "message": "CAE apagado en configuración.",
        })
    if not (str(cfg.get("cert_pem") or "").strip() or str(cfg.get("cert_path") or "").strip()) or not (
        str(cfg.get("key_pem") or "").strip() or str(cfg.get("key_path") or "").strip()
    ):
        return jsonify({
            "status": "error",
            "config": masked,
            "message": "Faltan el certificado o la clave de ARCA.",
        })
    try:
        afip = AfipWsfeClient(
            env=str(cfg["env"]),
            cuit=str(cfg["cuit"]),
            cert_path=str(cfg["cert_path"]),
            key_path=str(cfg["key_path"]),
            cert_pem=str(cfg.get("cert_pem") or ""),
            key_pem=str(cfg.get("key_pem") or ""),
            db_read=_get_setting,
            db_write=_set_setting,
        )
        ping = afip.ping()
        return jsonify({"status": "ok", "config": masked, "ping": ping})
    except Exception as e:
        return jsonify({
            "status": "error",
            "config": masked,
            "message": str(e),
        })


@bp.delete("/<int:invoice_id>")
@jwt_required(optional=True)
def delete_invoice(invoice_id: int):
    """
    Baja lógica de una factura (solo si no tiene pagos imputados).
    """
    x = Invoice.query.get_or_404(invoice_id)
    if getattr(x, "is_deleted", False):
        return jsonify(_invoice_to_dict(x))
    has_alloc = PaymentAllocation.query.filter_by(invoice_id=x.id).count() > 0
    try:
        paid_total = Decimal(str(x.paid_total))
    except Exception:
        paid_total = Decimal("0")
    if has_alloc or paid_total > 0:
        return jsonify({"error": "invoice_has_payments"}), 409

    ident = get_jwt_identity()
    deleted_by_user_id = None
    if ident:
        try:
            deleted_by_user_id = int(ident)
        except Exception:
            deleted_by_user_id = None

    x.is_deleted = True
    x.deleted_at = datetime.utcnow()
    x.deleted_by_user_id = deleted_by_user_id
    x.status = "VOID"
    db.session.commit()
    return jsonify(_invoice_to_dict(x))


# ─────────────────────────────────────────────
# PDF Download
# ─────────────────────────────────────────────

@bp.get("/<int:invoice_id>/pdf")
@jwt_required(optional=True)
def download_invoice_pdf(invoice_id: int):
    """Genera y descarga la factura como PDF."""
    x = Invoice.query.get_or_404(invoice_id)

    from ..billing.pdf import generate_invoice_pdf
    pdf_bytes = generate_invoice_pdf(x)

    filename = _pdf_filename(x)
    resp = make_response(pdf_bytes)
    resp.headers["Content-Type"] = "application/pdf"
    resp.headers["Content-Disposition"] = f'inline; filename="{filename}"'
    return resp


def _pdf_filename(x: Invoice) -> str:
    pv = str(x.point_of_sale).zfill(5)
    num = str(x.cbte_number or x.id).zfill(8)
    from ..billing.pdf import display_invoice_type

    return f"factura_{display_invoice_type(x)}_{pv}_{num}.pdf"


# ─────────────────────────────────────────────
# Enviar factura por email
# ─────────────────────────────────────────────

@bp.post("/<int:invoice_id>/send_email")
@jwt_required(optional=True)
def send_invoice_email(invoice_id: int):
    """
    Genera el PDF y lo envía por email al cliente.

    Body opcional:
    {
      "to": "override@email.com"   // si no se indica, usa el email del cliente
    }

    Requiere configuración SMTP en settings:
      smtp.host, smtp.port, smtp.user, smtp.password, smtp.from_email, smtp.use_tls
    """
    x = Invoice.query.get_or_404(invoice_id)
    data = request.get_json(silent=True) or {}

    # Determinar destinatario
    client = Client.query.get(x.client_id)
    to_email = data.get("to") or (client.email if client else None)
    if not to_email:
        return jsonify({"error": "no_email", "message": "El cliente no tiene email configurado."}), 400

    # Configuración SMTP
    smtp_host = _get_setting("smtp.host")
    smtp_port = int(_get_setting("smtp.port", "587") or "587")
    smtp_user = _get_setting("smtp.user")
    smtp_password = _get_setting("smtp.password")
    smtp_from = _get_setting("smtp.from_email") or smtp_user
    smtp_tls = (_get_setting("smtp.use_tls", "true") or "true").lower() in ("1", "true", "yes")

    if not smtp_host or not smtp_user or not smtp_password:
        return jsonify({
            "error": "smtp_not_configured",
            "message": "Configurá SMTP en Ajustes (smtp.host, smtp.user, smtp.password).",
        }), 400

    # Generar PDF
    from ..billing.pdf import generate_invoice_pdf
    pdf_bytes = generate_invoice_pdf(x)
    filename = _pdf_filename(x)

    # Construir nombre del emisor
    issuer_name = _get_setting("issuer.name", "Connect ISP")

    # Armar email
    pv = str(x.point_of_sale).zfill(5)
    num = str(x.cbte_number or x.id).zfill(8)
    from ..billing.pdf import display_invoice_type

    shown_type = display_invoice_type(x)
    shown_word = "Factura" if shown_type in ("A", "B") else "Comprobante"
    subject = f"{issuer_name} — {shown_word} {shown_type} {pv}-{num}"

    total_str = f"${Decimal(str(x.total)):,.2f}"
    due_str = x.due_date.strftime("%d/%m/%Y") if x.due_date else "N/A"
    client_name = client.full_name if client else f"Cliente #{x.client_id}"

    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
        <h2 style="color: #1a1a2e;">{issuer_name}</h2>
        <p>Estimado/a <b>{client_name}</b>,</p>
        <p>Le enviamos adjunta su factura correspondiente:</p>
        <table style="border-collapse: collapse; width: 100%; margin: 16px 0;">
            <tr style="background: #f5f5f5;">
                <td style="padding: 8px; border: 1px solid #ddd;"><b>Comprobante</b></td>
                <td style="padding: 8px; border: 1px solid #ddd;">{shown_word} {shown_type} {pv}-{num}</td>
            </tr>
            <tr>
                <td style="padding: 8px; border: 1px solid #ddd;"><b>Total</b></td>
                <td style="padding: 8px; border: 1px solid #ddd;">{total_str}</td>
            </tr>
            <tr style="background: #f5f5f5;">
                <td style="padding: 8px; border: 1px solid #ddd;"><b>Vencimiento</b></td>
                <td style="padding: 8px; border: 1px solid #ddd;">{due_str}</td>
            </tr>
        </table>
        <p>Por favor, no dude en contactarnos ante cualquier consulta.</p>
        <p style="color: #999; font-size: 12px;">Este es un mensaje automático generado por {issuer_name}.</p>
    </div>
    """

    msg = MIMEMultipart()
    msg["From"] = f"{issuer_name} <{smtp_from}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    # Adjuntar PDF
    part = MIMEBase("application", "pdf")
    part.set_payload(pdf_bytes)
    encoders.encode_base64(part)
    part.add_header("Content-Disposition", f'attachment; filename="{filename}"')
    msg.attach(part)

    # Enviar
    try:
        if smtp_tls:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=15)
            server.ehlo()
            server.starttls()
        else:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=15)
            server.ehlo()

        server.login(smtp_user, smtp_password)
        server.sendmail(smtp_from, [to_email], msg.as_string())
        server.quit()
    except Exception as e:
        logger.exception("Error enviando email de factura #%d a %s", invoice_id, to_email)
        return jsonify({
            "error": "send_failed",
            "message": f"Error al enviar: {e}",
        }), 500

    return jsonify({
        "ok": True,
        "to": to_email,
        "message": f"Factura enviada a {to_email}",
    })

