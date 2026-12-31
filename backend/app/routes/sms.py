"""Configuración e historial de los recordatorios de pago por SMS."""
from __future__ import annotations

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from ..extensions import db
from ..models.sms_message import SmsMessage
from ..sms import service, smsgate

bp = Blueprint("sms", __name__, url_prefix="/api/sms")


def _bad(e: Exception):
    db.session.rollback()
    return jsonify({"error": "invalid_sms_config", "message": str(e)}), 400


@bp.get("/config")
@jwt_required(optional=True)
def get_config():
    return jsonify(service.public_config())


@bp.put("/config")
@jwt_required(optional=True)
def put_config():
    data = request.get_json(silent=True) or {}
    try:
        service.save_config(data)
    except service.SmsConfigError as e:
        return _bad(e)
    return jsonify(service.public_config())


@bp.get("/preview")
@jwt_required(optional=True)
def preview():
    overrides = {
        k: request.args[k]
        for k in (*service.INT_FIELDS, "phone_prefix", *service.MESSAGE_FIELDS)
        if k in request.args
    }
    try:
        cfg = service.apply_overrides(service.config(), overrides)
    except service.SmsConfigError as e:
        return _bad(e)
    return jsonify(service.preview(cfg))


@bp.post("/test")
@jwt_required(optional=True)
def test_connection():
    data = request.get_json(silent=True) or {}
    raw_url = str(data.get("server_url") or "").strip() or service.server_url()
    username = str(data.get("username") or "").strip() or service.username()
    password = str(data.get("password") or "").strip() or service.token()
    if not raw_url or not username or not password:
        return jsonify({"ok": False, "message": "Cargá la URL del servidor, el usuario y la contraseña."}), 400
    try:
        server_url = smsgate.normalize_server_url(raw_url)
    except ValueError as e:
        return jsonify({"ok": False, "message": str(e)}), 400
    try:
        info = smsgate.check_credentials(server_url, username, password)
    except smsgate.SmsGateError as e:
        return jsonify({"ok": False, "message": e.message}), 502
    count = int(info.get("devices") or 0)
    if count == 0:
        return jsonify({"ok": False, "message": "Las credenciales son válidas, pero no hay un celular conectado."}), 502
    label = "celular conectado" if count == 1 else "celulares conectados"
    return jsonify({"ok": True, "message": f"SMS Gateway aceptó las credenciales. Hay {count} {label}."})


@bp.post("/send-test")
@jwt_required(optional=True)
def send_test():
    data = request.get_json(silent=True) or {}
    try:
        msg = service.send_test(str(data.get("phone") or ""), data, data.get("has_portal", True) is not False)
    except service.SmsConfigError as e:
        return _bad(e)
    return jsonify(service.message_dict(msg))


@bp.get("/messages")
@jwt_required(optional=True)
def list_messages():
    try:
        limit = min(200, max(1, int(request.args.get("limit") or 50)))
    except ValueError:
        limit = 50
    rows = SmsMessage.query.order_by(SmsMessage.id.desc()).limit(limit).all()
    return jsonify({"items": [service.message_dict(m) for m in rows]})
