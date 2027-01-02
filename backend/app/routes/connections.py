from datetime import datetime
from typing import Optional

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required
from sqlalchemy import case, func, or_

from ..extensions import db
from ..models.client import Client
from ..models.connection import Connection
from ..models.invoice import Invoice
from .invoices import unpaid_invoice_counts
from ..models.mikrotik_server import MikrotikServer
from ..network.ip_pool import PoolError, resolve_ip_for_connection
from ..tasks.queue import (
    JOB_MT_CREATE_PPP_SECRET,
    JOB_MT_DELETE_PPP_SECRET,
    JOB_MT_SET_PPP_PROFILE,
    JOB_MT_SET_PPP_CREDENTIALS,
    JOB_MT_SET_PPP_REMOTE_ADDRESS,
    enqueue_job,
)
from ..smartolt.authorize_type import OnuTypeError, flag_from_payload, resolve_authorize_type
from ..validation import ValidationError, optional_str


def _onu_authorize_type_from(data: dict, pon_sn):
    try:
        return resolve_authorize_type(pon_sn, flag_from_payload(data, "onu_is_huawei"), data.get("onu_other_type"))
    except OnuTypeError as e:
        return jsonify({"error": "onu_type_required", "message": e.message}), 400


def _retired_connection_error(x: Connection):
    client = Client.query.get(x.client_id)
    if x.status == "DISABLED" or (client and (not client.is_active or getattr(client, "status", "ACTIVE") == "RETIRED")):
        return jsonify({
            "error": "client_retired",
            "message": "El cliente está retirado. No se puede cortar ni restaurar esta conexión.",
        }), 409
    return None


def _pool_error_response(e: PoolError):
    """Mapea PoolError a respuesta HTTP."""
    payload = {"error": e.code}
    payload.update(e.extra or {})
    status = 400 if e.code in ("ip_invalid", "ip_already_taken") else 409
    return jsonify(payload), status


def _parse_billing_day(raw) -> int | None:
    """None = hereda día global. 1–28 = override. Lanza ValueError si es inválido."""
    if raw is None:
        return None
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("", "null", "none", "global"):
            return None
        raw = s
    if raw is False:
        return None
    try:
        day = int(raw)
    except (TypeError, ValueError) as e:
        raise ValueError("invalid_billing_day") from e
    if day < 1 or day > 28:
        raise ValueError("invalid_billing_day")
    return day

bp = Blueprint("connections", __name__, url_prefix="/api/connections")


def _iso(dt: Optional[datetime]):
    """Serializa un datetime UTC naive como ISO con offset (`+00:00`)."""
    if dt is not None and getattr(dt, "year", 9999) < 1990:
        return None
    from ..timezone import iso_utc
    return iso_utc(dt)


def _parse_mt_datetime(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    s = str(v).strip()
    if not s or s.lower() in ("never", "0", "none"):
        return None
    # formatos comunes:
    # - 2026-01-31 10:32:11
    # - jan/31/2026 10:32:11
    try_formats = [
        "%Y-%m-%d %H:%M:%S",
        "%b/%d/%Y %H:%M:%S",
        "%b/%d/%Y %H:%M:%S.%f",
    ]
    # normaliza month abreviado: "jan/.." -> "Jan/.."
    if len(s) >= 3 and s[0:3].isalpha():
        s2 = s[0:3].title() + s[3:]
    else:
        s2 = s
    for fmt in try_formats:
        try:
            return datetime.strptime(s2, fmt)
        except Exception:
            continue
    return None


def _conn_to_dict(x: Connection) -> dict:
    status_ui = "Suspend" if x.status == "CUT" else "Active"
    server_name = None
    if getattr(x, "server_id", None):
        s = MikrotikServer.query.get(int(x.server_id))
        server_name = s.name if s else None
    return {
        "id": x.id,
        "client_id": x.client_id,
        "server_id": getattr(x, "server_id", None),
        "server_name": server_name,
        "service_address": x.service_address,
        "location": x.location,
        "plan_profile": x.plan_profile,
        "status": x.status,
        "status_ui": status_ui,
        "mikrotik_profile": x.mikrotik_profile,
        "pppoe_name": x.pppoe_name(),
        "pppoe_username": x.pppoe_name(),
        "pppoe_password": x.pppoe_password(),
        "ip": getattr(x, "ip", None),
        "ip_is_fixed": bool(getattr(x, "ip_is_fixed", False)),
        "pon_sn": getattr(x, "pon_sn", None),
        "onu_authorize_type": getattr(x, "onu_authorize_type", None),
        "billing_day": getattr(x, "billing_day", None),
        "prorate_first_month": bool(getattr(x, "prorate_first_month", True)),
        "last_uptime": getattr(x, "last_uptime", None),
        "last_connected_at": _iso(getattr(x, "last_connected_at", None)),
        "last_disconnected_at": _iso(getattr(x, "last_disconnected_at", None)),
        "last_seen_at": _iso(getattr(x, "last_seen_at", None)),
    }


@bp.get("")
@jwt_required(optional=True)
def list_connections():
    """Listado paginado de conexiones con datos del titular y su deuda."""
    q = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip().upper()
    debt_filter = (request.args.get("debt") or "").strip().lower()
    server_id = request.args.get("server_id", type=int)
    sort_by = (request.args.get("sort_by") or "id").strip()
    sort_dir = "asc" if (request.args.get("sort_dir") or "desc").strip().lower() == "asc" else "desc"
    limit = max(1, min(request.args.get("limit", 25, type=int) or 25, 500))
    offset = max(0, request.args.get("offset", 0, type=int) or 0)

    balance_expr = case(
        (Invoice.total > Invoice.paid_total, Invoice.total - Invoice.paid_total),
        else_=0,
    )
    debt_sq = (
        db.session.query(func.coalesce(func.sum(balance_expr), 0))
        .filter(Invoice.client_id == Connection.client_id)
        .filter(Invoice.is_deleted.is_(False))
        .filter(Invoice.status == "ISSUED")
        .correlate(Connection)
        .scalar_subquery()
    )

    filters = []
    if q:
        like = f"%{q}%"
        ors = [
            Client.full_name.ilike(like),
            Client.dni.ilike(like),
            Client.cuit.ilike(like),
            Client.phone.ilike(like),
            Connection.service_address.ilike(like),
            Connection.pppoe_username.ilike(like),
            Connection.ip.ilike(like),
            Connection.plan_profile.ilike(like),
        ]
        if q.isdigit():
            ors += [Connection.id == int(q), Connection.client_id == int(q)]
        filters.append(or_(*ors))
    if status in ("ACTIVE", "CUT"):
        filters.append(Connection.status == status)
    if server_id:
        filters.append(Connection.server_id == server_id)
    if debt_filter == "debtors":
        filters.append(debt_sq > 0)
        filters.append(Client.status != "RETIRED")
        filters.append(Client.is_active.is_(True))
    elif debt_filter == "current":
        filters.append(debt_sq <= 0)

    base = db.session.query(Connection).join(Client, Client.id == Connection.client_id).filter(*filters)
    total = base.order_by(None).count()

    sort_map = {
        "id": Connection.id,
        "client": Client.full_name,
        "plan": Connection.plan_profile,
        "status": Connection.status,
        "server": Connection.server_id,
        "debt": debt_sq,
    }
    sort_expr = sort_map.get(sort_by, Connection.id)
    order = sort_expr.asc() if sort_dir == "asc" else sort_expr.desc()
    rows = (
        db.session.query(Connection, Client, debt_sq.label("debt_total"))
        .join(Client, Client.id == Connection.client_id)
        .filter(*filters)
        .order_by(order, Connection.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    server_ids = {int(x.server_id) for x, _, _ in rows if x.server_id}
    servers = (
        {int(s.id): s.name for s in MikrotikServer.query.filter(MikrotikServer.id.in_(server_ids)).all()}
        if server_ids
        else {}
    )
    unpaid_map = unpaid_invoice_counts(x.client_id for x, _, _ in rows)
    items = [
        {
            "id": x.id,
            "client_id": x.client_id,
            "client_name": c.full_name,
            "client_status": c.status,
            "client_phone": c.phone,
            "debt_total": str(debt or 0),
            "unpaid_invoices": unpaid_map.get(int(x.client_id), 0),
            "credit_balance": str(c.credit_balance or 0),
            "server_id": x.server_id,
            "server_name": servers.get(int(x.server_id)) if x.server_id else None,
            "service_address": x.service_address,
            "plan_profile": x.plan_profile,
            "status": x.status,
            "pppoe_name": x.pppoe_name(),
            "ip": x.ip,
        }
        for x, c, debt in rows
    ]
    return jsonify({"items": items, "total": int(total), "limit": limit, "offset": offset})


def _bulk_connection_ids() -> list[int]:
    data = request.get_json(silent=True) or {}
    raw = data.get("connection_ids") or []
    if not isinstance(raw, list):
        return []
    out = []
    for v in raw[:500]:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            continue
    return sorted(set(out))


@bp.post("/bulk/cut")
@jwt_required(optional=True)
def bulk_cut_connections():
    ids = _bulk_connection_ids()
    if not ids:
        return jsonify({"error": "connection_ids_required", "message": "Seleccioná al menos una conexión."}), 400
    cut_profile = ((request.get_json(silent=True) or {}).get("cut_profile") or "suspended").strip()

    conns = Connection.query.filter(Connection.id.in_(ids)).all()
    for x in conns:
        x.status = "CUT"
        x.mikrotik_profile = cut_profile
    db.session.commit()

    jobs = []
    for x in conns:
        if not x.server_id:
            continue
        j = enqueue_job(
            job_type=JOB_MT_SET_PPP_PROFILE,
            payload={"name": x.pppoe_name(), "profile": cut_profile},
            server_id=int(x.server_id),
        )
        jobs.append({"job_id": int(j.id), "connection_id": int(x.id)})
    return jsonify({"status": "cut", "updated": len(conns), "jobs": jobs})


@bp.post("/bulk/restore")
@jwt_required(optional=True)
def bulk_restore_connections():
    ids = _bulk_connection_ids()
    if not ids:
        return jsonify({"error": "connection_ids_required", "message": "Seleccioná al menos una conexión."}), 400

    conns = Connection.query.filter(Connection.id.in_(ids)).all()
    for x in conns:
        x.status = "ACTIVE"
        x.mikrotik_profile = x.plan_profile
    db.session.commit()

    jobs = []
    for x in conns:
        if not x.server_id:
            continue
        j = enqueue_job(
            job_type=JOB_MT_SET_PPP_PROFILE,
            payload={"name": x.pppoe_name(), "profile": x.plan_profile},
            server_id=int(x.server_id),
        )
        jobs.append({"job_id": int(j.id), "connection_id": int(x.id)})
    return jsonify({"status": "restored", "updated": len(conns), "jobs": jobs})


@bp.post("")
@jwt_required(optional=True)
def create_connection():
    """
    Crea una conexión para un cliente existente y crea el PPPoE secret en Mikrotik.

    Body:
    {
      "client_id": 123,
      "service_address": "...",
      "plan_profile": "50M",
      "provision_mikrotik": true
    }
    """
    data = request.get_json(force=True) or {}
    provision_mikrotik = bool(data.get("provision_mikrotik", True))
    client_id = data.get("client_id")
    server_id = data.get("server_id")
    plan_profile = (data.get("plan_profile") or "").strip()
    requested_ip = (data.get("ip") or "").strip() or None
    pppoe_username = (data.get("pppoe_username") or "").strip() or None
    pppoe_password = (data.get("pppoe_password") or "").strip() or None

    if not client_id:
        return jsonify({"error": "client_id_required"}), 400
    if not plan_profile:
        return jsonify({"error": "plan_profile_required"}), 400
    if not (data.get("location_url") or "").strip():
        return jsonify({"error": "location_url_required", "message": "Ingresá la ubicación y verificá la cobertura."}), 400

    try:
        ip, ip_autoassigned = resolve_ip_for_connection(
            server_id=int(server_id) if server_id else None,
            requested_ip=requested_ip,
        )
    except PoolError as e:
        return _pool_error_response(e)

    client = Client.query.get_or_404(int(client_id))
    try:
        service_address = optional_str(data.get("service_address"), 255, "service_address")
        location = optional_str(data.get("location"), 255, "location")
        pon_sn = optional_str(data.get("pon_sn"), 64, "pon_sn")
        location_url = optional_str(data.get("location_url"), 1000, "location_url")
    except ValidationError as e:
        return e.to_response()
    # Si estaba retirado, al crear una nueva conexión vuelve a ACTIVE
    if getattr(client, "status", "ACTIVE") == "RETIRED":
        client.status = "ACTIVE"
        client.is_active = True

    try:
        billing_day = _parse_billing_day(data.get("billing_day")) if "billing_day" in data else None
    except ValueError:
        return jsonify({"error": "invalid_billing_day", "message": "El día de facturación debe ser 1–28 o vacío (día global)."}), 400
    prorate = data.get("prorate_first_month", True)
    if not isinstance(prorate, bool):
        prorate = str(prorate).lower() not in ("0", "false", "no")

    onu_authorize_type = _onu_authorize_type_from(data, pon_sn)
    if isinstance(onu_authorize_type, tuple):
        return onu_authorize_type

    x = Connection(
        client_id=client.id,
        server_id=(int(server_id) if server_id else None),
        service_address=service_address,
        location=location,
        plan_profile=plan_profile,
        billing_day=billing_day,
        prorate_first_month=prorate,
        status="ACTIVE",
        mikrotik_profile=plan_profile,
        ip=ip,
        # ip_is_fixed solo si la IP fue puesta a mano por el usuario; las autoasignadas
        # quedan como "del pool" (no fijas) para poder reasignarse libremente.
        ip_is_fixed=bool(ip) and not ip_autoassigned,
        pppoe_username=pppoe_username,
        pppoe_password_value=pppoe_password,
        pon_sn=pon_sn,
    )
    x.onu_authorize_type = onu_authorize_type
    db.session.add(x)
    db.session.flush()  # asigna x.id (pppoe)

    # Default credentials si no vinieron
    if not x.pppoe_username:
        x.pppoe_username = str(x.id)
    if not x.pppoe_password_value:
        x.pppoe_password_value = str(x.id)

    # Orden de instalación: misma transacción que la conexión, así si el mapa
    # no responde no queda una conexión sin orden.
    from ..maps.service import CoverageCheckFailed, create_order as create_installation_order

    try:
        installation_order = create_installation_order(
            client_id=int(client.id),
            connection_id=int(x.id),
            location_url=location_url,
        )
    except CoverageCheckFailed as e:
        db.session.rollback()
        return e.to_response()
    db.session.commit()

    jobs = []
    if provision_mikrotik and x.server_id:
        j = enqueue_job(
            job_type=JOB_MT_CREATE_PPP_SECRET,
            payload={
                "name": x.pppoe_name(),
                "password": x.pppoe_password(),
                "profile": x.plan_profile,
                "remote_address": (x.ip or None),
                "comment": (client.full_name or "").strip(),
            },
            server_id=int(x.server_id),
        )
        jobs.append({"job_id": int(j.id), "type": j.job_type, "connection_id": int(x.id)})

    out = {"connection": _conn_to_dict(x), "jobs": jobs}
    if installation_order is not None:
        out["installation_order"] = {
            "id": int(installation_order.id),
            "status": installation_order.status,
            "nap_name": installation_order.nap_name,
            "fiber_meters": (str(installation_order.fiber_meters) if installation_order.fiber_meters is not None else None),
            "expires_at": (installation_order.expires_at.isoformat() if installation_order.expires_at else None),
            "last_maps_error": installation_order.last_maps_error,
        }
    return jsonify(out), 201


@bp.put("/<int:connection_id>")
@jwt_required(optional=True)
def update_connection(connection_id: int):
    """
    Edita datos de la conexión. Si cambia `plan_profile` puede sincronizar Mikrotik.
    """
    data = request.get_json(force=True) or {}
    sync_mikrotik = bool(data.get("sync_mikrotik", True))
    x = Connection.query.get_or_404(connection_id)
    old_name = x.pppoe_name()
    old_server_id = int(x.server_id) if x.server_id else None

    if "service_address" in data:
        try:
            x.service_address = optional_str(data.get("service_address"), 255, "service_address")
        except ValidationError as e:
            return e.to_response()
    if "location" in data:
        try:
            x.location = optional_str(data.get("location"), 255, "location")
        except ValidationError as e:
            return e.to_response()
    if "server_id" in data:
        x.server_id = int(data.get("server_id")) if data.get("server_id") else None

    ip_changed = False
    if "ip" in data:
        raw = (data.get("ip") or "").strip()
        try:
            new_ip, ip_autoassigned = resolve_ip_for_connection(
                server_id=int(x.server_id) if x.server_id else None,
                requested_ip=raw,
                excluding_connection_id=int(x.id),
            )
        except PoolError as e:
            db.session.rollback()
            return _pool_error_response(e)
        x.ip = new_ip
        # Solo se considera "fija" si la IP la puso el usuario explícitamente
        x.ip_is_fixed = bool(new_ip) and not ip_autoassigned
        ip_changed = True

    creds_changed = False
    if "pppoe_username" in data:
        raw = (data.get("pppoe_username") or "").strip()
        x.pppoe_username = raw or str(x.id)
        creds_changed = True
    if "pppoe_password" in data:
        raw = (data.get("pppoe_password") or "").strip()
        x.pppoe_password_value = raw or str(x.id)
        creds_changed = True

    if "pon_sn" in data or "onu_is_huawei" in data or "onu_other_type" in data:
        try:
            if "pon_sn" in data:
                x.pon_sn = optional_str(data.get("pon_sn"), 64, "pon_sn")
        except ValidationError as e:
            return e.to_response()
        onu_authorize_type = _onu_authorize_type_from(data, x.pon_sn)
        if isinstance(onu_authorize_type, tuple):
            return onu_authorize_type
        x.onu_authorize_type = onu_authorize_type

    if "plan_profile" in data:
        plan_profile = (data.get("plan_profile") or "").strip()
        if not plan_profile:
            return jsonify({"error": "plan_profile_required"}), 400
        x.plan_profile = plan_profile
        # Si estaba ACTIVE, el profile en MT debería quedar igual al plan
        if x.status == "ACTIVE":
            x.mikrotik_profile = plan_profile

    if "billing_day" in data:
        try:
            x.billing_day = _parse_billing_day(data.get("billing_day"))
        except ValueError:
            return jsonify({"error": "invalid_billing_day", "message": "El día de facturación debe ser 1–28 o vacío (día global)."}), 400

    if "prorate_first_month" in data:
        prorate = data.get("prorate_first_month")
        if isinstance(prorate, bool):
            x.prorate_first_month = prorate
        else:
            x.prorate_first_month = str(prorate).lower() not in ("0", "false", "no")

    db.session.commit()

    jobs = []

    # Si cambió el server, movemos el secret: delete en el viejo + create en el nuevo
    new_server_id = int(x.server_id) if x.server_id else None
    server_changed = ("server_id" in data) and (new_server_id != old_server_id)
    if sync_mikrotik and server_changed:
        if old_server_id:
            j = enqueue_job(
                job_type=JOB_MT_DELETE_PPP_SECRET,
                payload={"name": old_name},
                server_id=old_server_id,
            )
            jobs.append({"job_id": int(j.id), "type": j.job_type, "connection_id": int(x.id), "server_id": old_server_id})
        if new_server_id:
            client_for_comment = Client.query.get(int(x.client_id)) if x.client_id else None
            comment = (client_for_comment.full_name if client_for_comment else "") or ""
            j = enqueue_job(
                job_type=JOB_MT_CREATE_PPP_SECRET,
                payload={
                    "name": x.pppoe_name(),
                    "password": x.pppoe_password(),
                    "profile": x.plan_profile,
                    "remote_address": (x.ip or None),
                    "comment": comment.strip(),
                },
                server_id=new_server_id,
            )
            jobs.append({"job_id": int(j.id), "type": j.job_type, "connection_id": int(x.id), "server_id": new_server_id})
        return jsonify({"connection": _conn_to_dict(x), "jobs": jobs})

    if sync_mikrotik and x.status == "ACTIVE" and "plan_profile" in data and x.server_id:
        j = enqueue_job(
            job_type=JOB_MT_SET_PPP_PROFILE,
            payload={"name": x.pppoe_name(), "profile": x.plan_profile},
            server_id=int(x.server_id),
        )
        jobs.append({"job_id": int(j.id), "type": j.job_type, "connection_id": int(x.id)})

    # Solo sincronizar IP en Mikrotik si se está asignando una IP fija (no si se deja vacío)
    if sync_mikrotik and ip_changed and (x.ip or "").strip() and x.server_id:
        j = enqueue_job(
            job_type=JOB_MT_SET_PPP_REMOTE_ADDRESS,
            payload={"name": x.pppoe_name(), "remote_address": (x.ip or "").strip()},
            server_id=int(x.server_id),
        )
        jobs.append({"job_id": int(j.id), "type": j.job_type, "connection_id": int(x.id)})

    if sync_mikrotik and creds_changed and x.server_id:
        j = enqueue_job(
            job_type=JOB_MT_SET_PPP_CREDENTIALS,
            payload={"old_name": old_name, "name": x.pppoe_name(), "password": x.pppoe_password()},
            server_id=int(x.server_id),
        )
        jobs.append({"job_id": int(j.id), "type": j.job_type, "connection_id": int(x.id)})

    return jsonify({"connection": _conn_to_dict(x), "jobs": jobs})


@bp.get("/<int:connection_id>/mt_status")
@jwt_required(optional=True)
def connection_mt_status(connection_id: int):
    """
    Estado en vivo desde Mikrotik:
    - ip asignada (active.address)
    - uptime
    - última conexión/desconexión (si el secret lo reporta)
    """
    from ..mikrotik.ros_client import MikrotikRosClient

    x = Connection.query.get_or_404(connection_id)
    if not x.server_id:
        return jsonify({
            "connection_id": x.id,
            "server_id": None,
            "active": False,
            "assigned_ip": None,
            "uptime": None,
            "last_connected_at": _iso(x.last_connected_at),
            "last_disconnected_at": _iso(x.last_disconnected_at),
            "fetched_at": None,
            "ip": x.ip,
            "ip_is_fixed": bool(getattr(x, "ip_is_fixed", False)),
            "unavailable_reason": "sin_servidor",
        })
    s = MikrotikServer.query.get(int(x.server_id))
    if not s:
        return jsonify({"error": "server_not_found"}), 404

    mt = MikrotikRosClient(host=str(s.host), user=str(s.username), password=str(s.password), port=int(s.port or 8728), use_ssl=bool(s.use_ssl))
    now = datetime.utcnow()
    try:
        mt.connect()
        active = mt.get_pppoe_active(name=x.pppoe_name())
        secret = mt.get_pppoe_secret(name=x.pppoe_name())

        ip = None
        uptime = None
        if active:
            ip = active.get("address") or active.get("remote-address") or active.get("ip")  # varía según ROS
            uptime = active.get("uptime")

        last_in = None
        last_out = None
        if secret:
            last_in = secret.get("last-logged-in") or secret.get("last-logged-in-time") or secret.get("last-login")
            last_out = secret.get("last-logged-out") or secret.get("last-logged-out-time") or secret.get("last-logout")

        x.last_seen_at = now
        # Si la IP NO está fija, actualizamos el último valor conocido
        if ip and not bool(getattr(x, "ip_is_fixed", False)):
            x.ip = str(ip)
        if uptime:
            x.last_uptime = str(uptime)
        dt_in = _parse_mt_datetime(str(last_in)) if last_in else None
        dt_out = _parse_mt_datetime(str(last_out)) if last_out else None
        if dt_in and dt_in.year >= 1990:
            x.last_connected_at = dt_in
        if dt_out and dt_out.year >= 1990:
            x.last_disconnected_at = dt_out
        db.session.commit()

        return jsonify(
            {
                "connection_id": x.id,
                "server_id": x.server_id,
                "active": bool(active),
                "assigned_ip": str(ip) if ip else None,
                "uptime": str(uptime) if uptime else None,
                "last_connected_at": _iso(x.last_connected_at),
                "last_disconnected_at": _iso(x.last_disconnected_at),
                "fetched_at": _iso(now),
                "ip": x.ip,
                "ip_is_fixed": bool(getattr(x, "ip_is_fixed", False)),
            }
        )
    except Exception as e:
        return jsonify({"error": "mikrotik_error", "message": str(e), "connection_id": x.id, "server_id": x.server_id}), 502
    finally:
        mt.close()


@bp.post("/<int:connection_id>/cut")
@jwt_required(optional=True)
def cut_connection(connection_id: int):
    """
    Corte por falta de pago:
    - cambia profile del secret a suspended (o el que se pase)
    - marca status CUT
    """
    data = request.get_json(silent=True) or {}
    cut_profile = (data.get("cut_profile") or "suspended").strip()

    x = Connection.query.get_or_404(connection_id)
    blocked = _retired_connection_error(x)
    if blocked:
        return blocked

    x.status = "CUT"
    x.mikrotik_profile = cut_profile
    db.session.commit()

    job_id = None
    if x.server_id:
        j = enqueue_job(
            job_type=JOB_MT_SET_PPP_PROFILE,
            payload={"name": x.pppoe_name(), "profile": cut_profile},
            server_id=int(x.server_id),
        )
        job_id = int(j.id)
    return jsonify({"status": "cut", "connection_id": x.id, "mikrotik_profile": x.mikrotik_profile, "job_id": job_id})


@bp.post("/<int:connection_id>/restore")
@jwt_required(optional=True)
def restore_connection(connection_id: int):
    """
    Restaurar servicio:
    - vuelve a aplicar profile del plan contratado
    - marca status ACTIVE
    """
    x = Connection.query.get_or_404(connection_id)
    blocked = _retired_connection_error(x)
    if blocked:
        return blocked

    x.status = "ACTIVE"
    x.mikrotik_profile = x.plan_profile
    db.session.commit()

    job_id = None
    if x.server_id:
        j = enqueue_job(
            job_type=JOB_MT_SET_PPP_PROFILE,
            payload={"name": x.pppoe_name(), "profile": x.plan_profile},
            server_id=int(x.server_id),
        )
        job_id = int(j.id)
    return jsonify({
        "status": "restored",
        "connection_id": x.id,
        "connection": _conn_to_dict(x),
        "mikrotik_profile": x.mikrotik_profile,
        "job_id": job_id,
    })


@bp.delete("/<int:connection_id>")
@jwt_required(optional=True)
def delete_connection(connection_id: int):
    provision_mikrotik = request.args.get("provision_mikrotik", "true").lower() != "false"
    x = Connection.query.get_or_404(connection_id)

    client_id = int(x.client_id)
    server_id = int(x.server_id) if x.server_id else None
    name = x.pppoe_name()

    # Desvincular órdenes de instalación (se conservan como historial del cliente)
    from ..models.installation_order import InstallationOrder
    InstallationOrder.query.filter_by(connection_id=int(x.id)).update(
        {"connection_id": None}, synchronize_session=False
    )

    db.session.delete(x)
    db.session.commit()

    jobs = []
    if provision_mikrotik and server_id:
        j = enqueue_job(job_type=JOB_MT_DELETE_PPP_SECRET, payload={"name": name}, server_id=server_id)
        jobs.append({"job_id": int(j.id), "type": j.job_type, "name": name})

    # Si el cliente quedó sin conexiones => RETIRED
    remaining = Connection.query.filter_by(client_id=client_id).count()
    if remaining == 0:
        c = Client.query.get(client_id)
        if c:
            c.status = "RETIRED"
            c.is_active = False
            db.session.commit()
    return jsonify({"status": "deleted", "connection_id": connection_id, "jobs": jobs})

