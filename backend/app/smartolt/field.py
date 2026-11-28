"""Operaciones de ONU que usa el instalador en la calle.

La VLAN, los perfiles y el tipo de ONU salen de configuración. La CVLAN sale
de la regla tarjeta/puerto cargada para cada servidor PPPoE.
"""
from __future__ import annotations

from typing import Optional

from ..extensions import db
from ..models.connection import Connection
from ..models.installation_order import InstallationOrder
from ..models.pon_port_rule import PonPortRule
from ..models.setting import Setting
from .client import SmartOltClient, SmartOltError
from .config import smartolt_writes_disabled
from .parse import extract_unconfigured, parse_location
from .service import invalidate, normalize_sn

DELETE_REASONS = ("Baja", "Cambio", "Traslado")

DEFAULTS = {
    "vlan": "100",
    "upload_profile": "500M",
    "download_profile": "500M",
    "authorize_onu_type": "GENERIC-GPON",
    "change_onu_type": "GENERIC-XGPON",
    "zone": "1",
    "onu_mode": "Routing",
    "pon_type": "gpon",
    "gpon_channel": "gpon",
    "default_olt_id": "",
}

_MISSING = {"specify_valid_field", "http_404", "onu_not_found", "not_found"}


class FieldError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def smartolt_message(error: SmartOltError) -> str:
    if error.code in _MISSING or error.status == 404:
        return "No encontramos esa ONU en SmartOLT."
    if error.status == 429:
        return "SmartOLT está limitando las consultas. Probá de nuevo en un momento."
    if error.code == "smartolt_unreachable":
        return "No pudimos comunicarnos con SmartOLT."
    msg = (error.message or "").strip()
    if msg and len(msg) < 240 and "traceback" not in msg.lower():
        return msg
    return "SmartOLT rechazó la operación."


def field_config() -> dict[str, str]:
    out: dict[str, str] = {}
    for key, default in DEFAULTS.items():
        row = Setting.query.get(f"smartolt.{key}")
        raw = str(row.value).strip() if row is not None and row.value else ""
        out[key] = raw or default
    return out


def public_config() -> dict:
    from .config import smartolt_api_key, smartolt_base_url

    config = field_config()
    return {
        "vlan": config["vlan"],
        "upload_profile": config["upload_profile"],
        "download_profile": config["download_profile"],
        "authorize_onu_type": config["authorize_onu_type"],
        "change_onu_type": config["change_onu_type"],
        "zone": config["zone"],
        "onu_mode": config["onu_mode"],
        "smartolt_configured": bool(smartolt_base_url() and smartolt_api_key()),
        "writes_enabled": not smartolt_writes_disabled(),
    }


def require_sn(raw: Optional[str]) -> str:
    sn = normalize_sn(raw)
    if not sn:
        raise FieldError("invalid_sn", "Ingresá el número de serie de la ONU.")
    if len(sn) < 4 or len(sn) > 32 or not sn.isalnum():
        raise FieldError("invalid_sn", "El número de serie solo puede tener letras y números.")
    return sn


def _ensure_writes() -> None:
    if smartolt_writes_disabled():
        raise FieldError(
            "smartolt_writes_disabled",
            "Los cambios en SmartOLT están deshabilitados en este entorno.",
            403,
        )


def _setting_int(config: dict, key: str, lo: int, hi: int) -> int:
    try:
        number = int(str(config.get(key) or "").strip())
    except ValueError:
        raise FieldError("invalid_setting", f"El valor de {key} en SmartOLT no es un número válido.", 409)
    if number < lo or number > hi:
        raise FieldError("invalid_setting", f"El valor de {key} en SmartOLT está fuera de rango.", 409)
    return number


def _setting_text(config: dict, key: str, label: str) -> str:
    value = str(config.get(key) or "").strip()
    if not value:
        raise FieldError("invalid_setting", f"Falta {label} en Configuración → SmartOLT.", 409)
    return value


def _missing(error: SmartOltError) -> bool:
    return error.code in _MISSING or error.status == 404


def connections_with_sn(sn: str) -> list[Connection]:
    tail = sn[-6:]
    rows = Connection.query.filter(Connection.pon_sn.ilike(f"%{tail}")).limit(50).all()
    return [row for row in rows if normalize_sn(row.pon_sn) == sn]


def _identities(sn: str, connections: list[Connection]) -> list[str]:
    found: list[str] = []
    for conn in connections:
        external_id = (conn.onu_external_id or "").strip()
        if external_id and external_id not in found:
            found.append(external_id)
    if sn not in found:
        found.append(sn)
    return found


def _with_onu(client: SmartOltClient, sn: str, connections: list[Connection], fn):
    last: Optional[SmartOltError] = None
    for external_id in _identities(sn, connections):
        try:
            return fn(external_id)
        except SmartOltError as error:
            last = error
            if not _missing(error):
                raise
    if last is not None and not _missing(last):
        raise last
    raise FieldError("onu_not_found", "No encontramos esa ONU en SmartOLT.", 404)


def _rule(board: int, port: int) -> PonPortRule:
    rule = PonPortRule.query.filter_by(board=board, port=port).first()
    if rule is None:
        raise FieldError(
            "cvlan_missing",
            f"No hay CVLAN para la tarjeta {board} puerto {port}. Cargala en Configuración → SmartOLT.",
            409,
        )
    return rule


def _server_name(rule: Optional[PonPortRule]) -> Optional[str]:
    if rule is None or rule.server is None:
        return None
    return rule.server.name


def _remember(conn: Connection, sn: str, server_id: Optional[int]) -> None:
    if normalize_sn(conn.pon_sn) != sn:
        conn.pon_sn = sn
    conn.onu_external_id = None
    conn.onu_type_name = None
    if server_id and not conn.server_id:
        conn.server_id = server_id
    invalidate(("details", sn))


def _forget(conn: Connection, *, drop_sn: bool) -> None:
    sn = normalize_sn(conn.pon_sn)
    if drop_sn:
        conn.pon_sn = None
    conn.onu_external_id = None
    conn.onu_type_name = None
    if sn:
        invalidate(("details", sn))


def consult(raw_sn: str) -> dict:
    sn = require_sn(raw_sn)
    client = SmartOltClient()
    connections = connections_with_sn(sn)
    data = None
    for external_id in _identities(sn, connections):
        try:
            data = client.get_onu_details(external_id)
            break
        except SmartOltError as error:
            if not _missing(error):
                raise
    if data is None:
        try:
            listed = client.onus_details_by_sn(sn)
        except SmartOltError as error:
            if _missing(error):
                raise FieldError("onu_not_found", "No encontramos esa ONU en SmartOLT.", 404)
            raise
        data = listed[0] if listed else None
    location = parse_location(data) if data else None
    if location is None:
        raise FieldError("onu_not_found", "No encontramos esa ONU en SmartOLT.", 404)
    rule = PonPortRule.query.filter_by(board=location["board"], port=location["port"]).first()
    server = _server_name(rule) or "Sin configurar"
    copy_text = (
        f"ONU: {sn}\n"
        f"Tarjeta: {location['board']}\n"
        f"Puerto: {location['port']}\n"
        f"Servidor: {server}"
    )
    return {
        "sn": sn,
        "board": location["board"],
        "port": location["port"],
        "olt": location["olt"] or None,
        "onu": location["onu"] or None,
        "cvlan": rule.cvlan if rule else None,
        "server_id": rule.server_id if rule else None,
        "server_name": server,
        "copy_text": copy_text,
    }


def authorize(raw_sn: str, order: Optional[InstallationOrder] = None) -> dict:
    _ensure_writes()
    sn = require_sn(raw_sn)
    config = field_config()
    client = SmartOltClient()
    record = None
    for item in extract_unconfigured(client.get_unconfigured_onus()):
        if normalize_sn(str(item.get("sn") or "")) == sn:
            record = item
            break
    if record is None:
        raise FieldError(
            "onu_not_unconfigured",
            "La ONU no está en el listado de sin configurar. Revisá el serial o esperá a que aparezca en la OLT.",
            409,
        )
    location = parse_location(record)
    if location is None:
        raise FieldError("onu_incomplete", "SmartOLT no informó la tarjeta y el puerto de esa ONU.", 502)
    olt = location["olt"] or config["default_olt_id"].strip()
    if not olt:
        raise FieldError(
            "olt_missing",
            "Esa ONU no trae OLT y no hay una OLT por defecto en Configuración → SmartOLT.",
            409,
        )
    rule = _rule(location["board"], location["port"])
    vlan = _setting_int(config, "vlan", 1, 4094)
    upload = _setting_text(config, "upload_profile", "el perfil de subida")
    download = _setting_text(config, "download_profile", "el perfil de bajada")
    onu_type = _setting_text(config, "authorize_onu_type", "el tipo de ONU al autorizar")
    name = sn
    if order is not None and order.client is not None and order.client.full_name:
        name = order.client.full_name.strip()[:64] or sn
    client.authorize_onu(
        {
            "olt_id": olt,
            "pon_type": _setting_text(config, "pon_type", "el tipo de PON"),
            "gpon_channel": _setting_text(config, "gpon_channel", "el canal GPON"),
            "board": location["board"],
            "port": location["port"],
            "sn": sn,
            "vlan": vlan,
            "onu_type": onu_type,
            "zone": _setting_text(config, "zone", "la zona"),
            "onu_mode": _setting_text(config, "onu_mode", "el modo de la ONU"),
            "onu_external_id": sn,
            "name": name,
            "cvlan": rule.cvlan,
            "upload_speed_profile_name": upload,
            "download_speed_profile_name": download,
        }
    )
    targets: list[Connection] = []
    if order is not None and order.connection is not None:
        targets = [order.connection]
    else:
        targets = connections_with_sn(sn)
    for conn in targets:
        _remember(conn, sn, rule.server_id)
    db.session.commit()
    return {
        "sn": sn,
        "board": location["board"],
        "port": location["port"],
        "olt": olt,
        "cvlan": rule.cvlan,
        "vlan": vlan,
        "server_name": _server_name(rule),
        "onu_type": onu_type,
        "upload_profile": upload,
        "download_profile": download,
        "name": name,
    }


def change_vlan(raw_sn: str) -> dict:
    _ensure_writes()
    sn = require_sn(raw_sn)
    vlan = _setting_int(field_config(), "vlan", 1, 4094)
    client = SmartOltClient()
    connections = connections_with_sn(sn)

    def run(external_id: str) -> None:
        client.update_main_vlan(external_id, vlan)
        client.resync_config(external_id)

    _with_onu(client, sn, connections, run)
    for conn in connections:
        conn.onu_type_name = None
    db.session.commit()
    return {"sn": sn, "vlan": vlan}


def change_type(raw_sn: str) -> dict:
    _ensure_writes()
    sn = require_sn(raw_sn)
    onu_type = _setting_text(field_config(), "change_onu_type", "el tipo de ONU")
    client = SmartOltClient()
    connections = connections_with_sn(sn)
    _with_onu(client, sn, connections, lambda external_id: client.change_onu_type(external_id, onu_type))
    for conn in connections:
        conn.onu_external_id = None
        conn.onu_type_name = None
        invalidate(("details", sn))
    db.session.commit()
    return {"sn": sn, "onu_type": onu_type}


def remove_onu(raw_sn: str, reason: str) -> dict:
    _ensure_writes()
    sn = require_sn(raw_sn)
    clean_reason = (reason or "").strip()
    if clean_reason not in DELETE_REASONS:
        raise FieldError("invalid_reason", "Elegí un motivo: Baja, Cambio o Traslado.")
    client = SmartOltClient()
    connections = connections_with_sn(sn)
    _with_onu(client, sn, connections, lambda external_id: client.delete_onu(external_id))
    for conn in connections:
        _forget(conn, drop_sn=clean_reason == "Baja")
    db.session.commit()
    return {"sn": sn, "reason": clean_reason}
