"""Configuración e historial de los recordatorios de pago por SMS."""
from __future__ import annotations

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from ..extensions import db
from ..models.sms_message import SmsMessage
from ..sms import broadnet, service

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
    token = str(data.get("token") or "").strip() or service.token()
    if not token:
        return jsonify({"ok": False, "message": "Cargá el token de BroadNet."}), 400
    try:
        broadnet.check_token(token)
    except broadnet.BroadnetError as e:
        return jsonify({"ok": False, "message": e.message}), 502
    return jsonify({"ok": True, "message": "BroadNet aceptó el token."})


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
