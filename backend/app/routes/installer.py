"""Portal del instalador: órdenes asignadas y herramientas de ONU."""
from functools import wraps

from flask import Blueprint, g, jsonify, request, send_file

from ..acl import load_staff_user, log_activity
from ..extensions import db
from ..logging_utils import slog
from ..maps.service import confirm_order
from ..models.installation_order import InstallationOrder, STATUS_INSTALADA, STATUS_RESERVADO
from ..models.mikrotik_server import MikrotikServer
from ..smartolt.client import SmartOltError, SmartOltNotConfigured
from ..smartolt.field import (
    FieldError,
    authorize,
    change_type,
    change_vlan,
    consult,
    public_config,
    remove_onu,
    smartolt_message,
)
from ..timezone import iso_utc

bp = Blueprint("installer", __name__, url_prefix="/api/installer")


def _json_error(error: FieldError):
    return jsonify({"error": error.code, "message": error.message}), error.status


def technician_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            user = load_staff_user()
        except Exception:
            user = None
        if user is None:
            return jsonify({"error": "unauthorized", "message": "Iniciá sesión para continuar."}), 401
        if not user.is_technician:
            return jsonify({"error": "not_technician", "message": "Esta cuenta no es de instalador."}), 403
        g.installer = user
        try:
            return fn(*args, **kwargs)
        except FieldError as error:
            db.session.rollback()
            return _json_error(error)
        except SmartOltNotConfigured:
            return jsonify({
                "error": "smartolt_not_configured",
                "message": "SmartOLT no está configurado.",
            }), 503
        except SmartOltError as error:
            db.session.rollback()
            return jsonify({"error": error.code or "smartolt_error", "message": smartolt_message(error)}), 502

    return wrapper


def _own_order(order_id: int) -> InstallationOrder:
    order = InstallationOrder.query.get(int(order_id))
    if order is None or order.technician_user_id != g.installer.id:
        raise FieldError("not_found", "No encontramos esa orden.", 404)
    return order


def _order_dict(order: InstallationOrder) -> dict:
    client = order.client
    conn = order.connection
    server_name = None
    if conn is not None and conn.server_id:
        server = MikrotikServer.query.get(conn.server_id)
        server_name = server.name if server else None
    return {
        "id": order.id,
        "created_at": iso_utc(order.created_at),
        "status": order.status,
        "client_name": client.full_name if client else None,
        "client_phone": client.phone if client else None,
        "service_address": conn.service_address if conn else None,
        "plan_profile": conn.plan_profile if conn else None,
        "pon_sn": conn.pon_sn if conn else None,
        "connection_id": order.connection_id,
        "server_name": server_name,
        "location_url": order.location_url,
        "latitude": str(order.latitude) if order.latitude is not None else None,
        "longitude": str(order.longitude) if order.longitude is not None else None,
        "nap_name": order.nap_name,
        "fiber_meters": str(order.fiber_meters) if order.fiber_meters is not None else None,
        "expires_at": iso_utc(order.expires_at),
        "confirmed_at": iso_utc(order.confirmed_at),
        "notes": order.notes,
        "technician": order.technician,
        "signed": bool(order.client_signature),
    }


def _audit(summary: str, ref_id: int | None = None, details: dict | None = None) -> None:
    user = g.installer
    log_activity(
        action="ACTION",
        module="installations",
        summary=summary[:255],
        user=user,
        status_code=200,
        ref_id=ref_id,
        details=details,
    )
    slog(
        module="INSTALL",
        action="FIELD",
        message=summary,
        user_id=user.id,
        ref_id=ref_id,
        ref_type="installation_order" if ref_id else None,
        details=details,
    )


def _body() -> dict:
    data = request.get_json(silent=True) or {}
    return data if isinstance(data, dict) else {}


def _optional_order(data: dict) -> InstallationOrder | None:
    raw = data.get("order_id")
    if raw in (None, ""):
        return None
    try:
        order_id = int(raw)
    except (TypeError, ValueError):
        raise FieldError("not_found", "No encontramos esa orden.", 404)
    return _own_order(order_id)


@bp.get("/me")
@technician_required
def me():
    user = g.installer
    return jsonify({
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name or user.username,
        "is_technician": True,
    })


@bp.get("/config")
@technician_required
def config():
    return jsonify(public_config())


@bp.get("/orders")
@technician_required
def list_orders():
    status = (request.args.get("status") or STATUS_RESERVADO).strip().upper()
    if status not in (STATUS_RESERVADO, STATUS_INSTALADA):
        return jsonify({"error": "invalid_status", "message": "El listado admite reservadas o instaladas."}), 400
    orders = (
        InstallationOrder.query.filter_by(technician_user_id=g.installer.id, status=status)
        .order_by(InstallationOrder.id.desc())
        .limit(100)
        .all()
    )
    return jsonify({"items": [_order_dict(order) for order in orders]})


@bp.get("/orders/<int:order_id>")
@technician_required
def get_order(order_id: int):
    order = _own_order(order_id)
    body = _order_dict(order)
    body["client_signature"] = order.client_signature
    return jsonify(body)


@bp.post("/orders/<int:order_id>/close")
@technician_required
def close_order(order_id: int):
    order = _own_order(order_id)
    if order.status != STATUS_RESERVADO:
        raise FieldError("invalid_status", "Solo se puede cerrar una orden que sigue reservada.", 409)
    data = _body()
    signature = str(data.get("signature") or "").strip()
    if not signature.startswith("data:image/png;base64,"):
        raise FieldError("signature_required", "El cliente tiene que firmar el conforme.")
    payload = signature.split(",", 1)[1] if "," in signature else ""
    if len(payload) < 80 or len(signature) > 400_000:
        raise FieldError("signature_invalid", "La firma no se pudo guardar. Que firme de nuevo.")
    order.client_signature = signature
    user = g.installer
    order.technician_user_id = user.id
    order.technician = (user.full_name or user.username)[:120]
    confirm_order(order, source="installer")
    db.session.commit()
    _audit(
        f"Cerró la orden #{order.id}. El cliente firmó el conforme.",
        order.id,
        {"status": order.status, "signed": True},
    )
    body = _order_dict(order)
    body["client_signature"] = order.client_signature
    return jsonify(body)


@bp.get("/orders/<int:order_id>/pdf")
@technician_required
def order_pdf(order_id: int):
    import io

    from ..maps.pdf import generate_work_order_pdf

    order = _own_order(order_id)
    pdf_bytes = generate_work_order_pdf(order)
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"orden_instalacion_{order.id}.pdf",
    )


@bp.post("/onu/consult")
@technician_required
def onu_consult():
    data = _body()
    order = _optional_order(data)
    result = consult(str(data.get("sn") or ""))
    _audit(
        f"Consultó ONU {result['sn']} (tarjeta {result['board']}, puerto {result['port']}, {result['server_name']})",
        order.id if order else None,
        {"sn": result["sn"]},
    )
    return jsonify(result)


@bp.post("/onu/authorize")
@technician_required
def onu_authorize():
    data = _body()
    order = _optional_order(data)
    result = authorize(str(data.get("sn") or ""), order)
    _audit(
        f"Autorizó ONU {result['sn']} en {result['server_name']} (CVLAN {result['cvlan']}, VLAN {result['vlan']})",
        order.id if order else None,
        result,
    )
    return jsonify(result)


@bp.post("/onu/vlan")
@technician_required
def onu_vlan():
    data = _body()
    order = _optional_order(data)
    result = change_vlan(str(data.get("sn") or ""))
    _audit(f"Pasó la ONU {result['sn']} a VLAN {result['vlan']}", order.id if order else None, result)
    return jsonify(result)


@bp.post("/onu/type")
@technician_required
def onu_type():
    data = _body()
    order = _optional_order(data)
    result = change_type(str(data.get("sn") or ""))
    _audit(f"Cambió el tipo de la ONU {result['sn']} a {result['onu_type']}", order.id if order else None, result)
    return jsonify(result)


@bp.post("/onu/delete")
@technician_required
def onu_delete():
    data = _body()
    order = _optional_order(data)
    result = remove_onu(str(data.get("sn") or ""), str(data.get("reason") or ""))
    _audit(f"Eliminó la ONU {result['sn']} por {result['reason']}", order.id if order else None, result)
    return jsonify(result)
