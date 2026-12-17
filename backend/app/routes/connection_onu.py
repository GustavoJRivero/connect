"""Administración de ONU/router desde el backoffice (SmartOLT).

Misma superficie que el portal del cliente, pero con JWT de staff y ACL de clientes.
"""
import time
from datetime import datetime, timedelta

from flask import jsonify, request
from flask_jwt_extended import jwt_required

from ..acl import log_activity
from ..models.auth_security import UserActivity
from ..models.connection import Connection
from ..smartolt import service
from ..smartolt.client import SmartOltError, SmartOltNotConfigured
from ..smartolt.config import smartolt_writes_disabled
from .connections import bp

ACTION_REBOOT = "ADMIN_ONU_REBOOT"
ACTION_WIFI = "ADMIN_ONU_WIFI"
ACTION_HOSTS = "ADMIN_ONU_HOSTS"

BUSY_MESSAGE = "SmartOLT está ocupado. Probá de nuevo en unos segundos."


def _error(code: str, message: str, status: int):
    return jsonify({"error": code, "message": message}), status


def _smartolt_error(e: SmartOltError):
    if isinstance(e, SmartOltNotConfigured):
        return _error(
            "smartolt_not_configured",
            "SmartOLT no está configurado. Revisá la integración en Configuración.",
            503,
        )
    if e.status == 429:
        return _error("busy", BUSY_MESSAGE, 429)
    if e.code == "tr069_unable_to_process_command":
        return _error(
            "device_unreachable",
            "No se pudo comunicar con el equipo. Verificá que esté encendido y en línea.",
            409,
        )
    if e.code == "smartolt_unreachable":
        return _error("smartolt_unreachable", "No se pudo consultar SmartOLT. Probá más tarde.", 502)
    return _error("smartolt_error", "No se pudo completar la operación con el equipo.", 502)


def _resolve(connection_id: int):
    conn = Connection.query.get(connection_id)
    if not conn:
        return None, None, _error("connection_not_found", "Conexión no encontrada.", 404)
    try:
        return conn, service.resolve_onu(conn), None
    except service.OnuUnavailable as e:
        return conn, None, _error(e.code, e.message, 404)
    except SmartOltError as e:
        return conn, None, _smartolt_error(e)


def _log(action: str, summary: str, conn: Connection, status_code: int, details: dict | None = None):
    log_activity(
        action=action,
        module="clients",
        summary=summary,
        ref_id=int(conn.client_id),
        status_code=status_code,
        details={"connection_id": int(conn.id), **(details or {})},
    )


def _restore_reboot(conn: Connection, onu: dict) -> None:
    """Recupera un reinicio en curso desde el log (p. ej. después de reiniciar el backend)."""
    if service.is_rebooting(onu["external_id"]):
        return
    since = datetime.utcnow() - timedelta(seconds=service.REBOOT_MAX_SECONDS)
    last = (
        UserActivity.query.filter(
            UserActivity.action == ACTION_REBOOT,
            UserActivity.status_code == 200,
            UserActivity.path == f"/api/connections/{conn.id}/onu/reboot",
            UserActivity.created_at >= since,
        )
        .order_by(UserActivity.created_at.desc())
        .first()
    )
    if last:
        elapsed = (datetime.utcnow() - last.created_at).total_seconds()
        service.mark_rebooting(onu["external_id"], time.time() - elapsed)


def _valid_ascii(value: str) -> bool:
    return all(32 <= ord(ch) <= 126 for ch in value)


@bp.get("/<int:connection_id>/onu")
@jwt_required(optional=True)
def admin_onu_overview(connection_id: int):
    conn, onu, err = _resolve(connection_id)
    if err:
        return err
    out = {
        "vendor": onu["vendor"],
        "model": onu["type_name"],
        "can_manage": not smartolt_writes_disabled(),
        "rebooting": False,
        "status": None,
        "signal": None,
    }
    _restore_reboot(conn, onu)
    ttl = service.REBOOT_STATUS_TTL if service.is_rebooting(onu["external_id"]) else service.STATUS_TTL
    try:
        out["status"] = service.onu_status(onu, ttl=ttl)
    except SmartOltError as e:
        if e.status == 429:
            return _smartolt_error(e)
        out["status"] = {
            "state": "UNKNOWN",
            "level": "unknown",
            "label": "Desconocido",
            "message": "No se pudo leer el estado",
        }
    if service.reboot_progress(onu["external_id"], out["status"]["state"]):
        out["rebooting"] = True
        return jsonify(out)
    if out["status"]["state"] == "ONLINE":
        try:
            out["signal"] = service.onu_signal(onu)
        except SmartOltError:
            out["signal"] = None
    return jsonify(out)


@bp.get("/<int:connection_id>/onu/wifi")
@jwt_required(optional=True)
def admin_onu_wifi(connection_id: int):
    _conn, onu, err = _resolve(connection_id)
    if err:
        return err
    try:
        networks = service.wifi_networks(onu)
    except SmartOltError as e:
        return _smartolt_error(e)
    return jsonify({"networks": networks, "can_manage": not smartolt_writes_disabled()})


@bp.post("/<int:connection_id>/onu/wifi")
@jwt_required(optional=True)
def admin_onu_wifi_update(connection_id: int):
    data = request.get_json(force=True) or {}
    band = str(data.get("band") or "").strip()
    ssid = str(data.get("ssid") or "").strip()
    password = str(data.get("password") or "")
    if band not in ("2.4", "5"):
        return _error("invalid_band", "Elegí la red de 2.4 GHz o 5 GHz.", 400)
    if not 1 <= len(ssid) <= 32 or not _valid_ascii(ssid):
        return _error(
            "invalid_ssid",
            "El nombre de la red debe tener entre 1 y 32 caracteres, sin acentos ni ñ.",
            400,
        )
    if not 8 <= len(password) <= 63 or not _valid_ascii(password):
        return _error(
            "invalid_password",
            "La contraseña debe tener entre 8 y 63 caracteres, sin acentos ni ñ.",
            400,
        )
    if smartolt_writes_disabled():
        return _error("smartolt_writes_disabled", "El cambio de WiFi está deshabilitado en este entorno.", 403)
    conn, onu, err = _resolve(connection_id)
    if err:
        return err
    try:
        service.set_wifi(onu, band, ssid, password)
    except SmartOltError as e:
        resp = _smartolt_error(e)
        if e.status != 429:
            _log(ACTION_WIFI, "Admin: cambio de WiFi fallido", conn, resp[1], {"band": band, "error": e.code})
        return resp
    _log(ACTION_WIFI, f"Admin: cambio de WiFi {band} GHz", conn, 200, {"band": band, "ssid": ssid})
    return jsonify({"ok": True})


@bp.post("/<int:connection_id>/onu/reboot")
@jwt_required(optional=True)
def admin_onu_reboot(connection_id: int):
    if smartolt_writes_disabled():
        return _error("smartolt_writes_disabled", "El reinicio del equipo está deshabilitado en este entorno.", 403)
    conn, onu, err = _resolve(connection_id)
    if err:
        return err
    _restore_reboot(conn, onu)
    if service.is_rebooting(onu["external_id"]):
        return _error("already_rebooting", "El equipo ya se está reiniciando. Esperá unos minutos.", 409)
    try:
        service.reboot(onu)
    except SmartOltError as e:
        resp = _smartolt_error(e)
        if e.status != 429:
            _log(ACTION_REBOOT, "Admin: reinicio de ONU fallido", conn, resp[1], {"error": e.code})
        return resp
    _log(ACTION_REBOOT, "Admin: reinicio de ONU", conn, 200)
    return jsonify({"ok": True})


@bp.get("/<int:connection_id>/onu/hosts")
@jwt_required(optional=True)
def admin_onu_hosts(connection_id: int):
    conn, onu, err = _resolve(connection_id)
    if err:
        return err
    cached = service.cached_router_hosts(onu)
    if cached is not None:
        return jsonify({"hosts": cached})
    if service.is_rebooting(onu["external_id"]):
        return _error("rebooting", "El equipo se está reiniciando. Esperá a que vuelva a estar en línea.", 409)
    try:
        hosts = service.router_hosts(onu)
    except SmartOltError as e:
        return _smartolt_error(e)
    _log(ACTION_HOSTS, "Admin: equipos conectados", conn, 200, {"count": len(hosts)})
    return jsonify({"hosts": hosts})
