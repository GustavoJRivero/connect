"""API de avisos a clientes (email / WhatsApp)."""

from __future__ import annotations

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from ..models.client import Client
from ..models.invoice import Invoice
from ..models.outbound_notice import OutboundNotice
from ..notifications.config import NOTICE_TYPES, notifications_config, whatsapp_config
from ..notifications.service import enqueue_notice, notice_to_dict, queue_due_notices
from ..notifications.whatsapp import WhatsAppNotConfigured, WhatsAppSendError, ping_credentials

bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@bp.get("/meta")
@jwt_required(optional=True)
def notifications_meta():
    from ..notifications.templates import templates_for_api

    cfg = notifications_config()
    wa = whatsapp_config()
    return jsonify({
        "notice_types": list(NOTICE_TYPES),
        "channels": ["EMAIL", "WHATSAPP"],
        "enabled": cfg.enabled,
        "email_enabled": cfg.email_enabled,
        "whatsapp_enabled": cfg.whatsapp_enabled,
        "whatsapp_configured": wa.configured,
        "whatsapp_ready": bool(wa.enabled and wa.configured),
        "due_soon_days": cfg.due_soon_days,
        "overdue_after_days": cfg.overdue_after_days,
        "types": cfg.types,
        "templates": wa.templates,
        "template_language": wa.template_language,
        "template_specs": templates_for_api(),
    })


@bp.post("/send")
@jwt_required(optional=True)
def send_notice():
    """
    Envío manual de un aviso.
    Body:
    {
      "client_id": 1,
      "notice_type": "OVERDUE",
      "invoice_id": 10,          // opcional
      "channels": ["WHATSAPP"],  // opcional; default según config
      "force": true              // siempre true en manual (nuevo dedupe)
    }
    """
    data = request.get_json(silent=True) or {}
    client_id = data.get("client_id")
    notice_type = (data.get("notice_type") or "").strip().upper()
    if not client_id:
        return jsonify({"error": "client_id_required", "message": "Indicá el cliente."}), 400
    if notice_type not in NOTICE_TYPES:
        return jsonify({
            "error": "invalid_notice_type",
            "message": f"Tipo inválido. Usá uno de: {', '.join(NOTICE_TYPES)}",
        }), 400

    client = Client.query.get(int(client_id))
    if not client:
        return jsonify({"error": "client_not_found"}), 404

    invoice_id = data.get("invoice_id")
    if invoice_id:
        inv = Invoice.query.get(int(invoice_id))
        if not inv or int(inv.client_id) != int(client_id):
            return jsonify({"error": "invoice_not_found"}), 404

    channels = data.get("channels")
    if channels is not None and not isinstance(channels, list):
        return jsonify({"error": "invalid_channels"}), 400

    try:
        rows = enqueue_notice(
            client_id=int(client_id),
            notice_type=notice_type,
            invoice_id=int(invoice_id) if invoice_id else None,
            channels=channels,
            trigger="MANUAL",
            force=True,
            commit=True,
        )
    except ValueError as e:
        return jsonify({"error": "invalid_request", "message": str(e)}), 400

    if not rows:
        return jsonify({
            "ok": False,
            "queued": 0,
            "message": "No se pudo encolar el aviso. Revisá que el cliente tenga email/teléfono y que el canal esté habilitado.",
        }), 400

    return jsonify({
        "ok": True,
        "queued": len(rows),
        "notices": [notice_to_dict(r) for r in rows],
        "message": f"Se encolaron {len(rows)} aviso(s).",
    })


@bp.get("")
@jwt_required(optional=True)
def list_notices():
    client_id = request.args.get("client_id")
    status = (request.args.get("status") or "").strip().upper()
    channel = (request.args.get("channel") or "").strip().upper()
    notice_type = (request.args.get("notice_type") or "").strip().upper()
    try:
        limit = min(200, max(1, int(request.args.get("limit") or 50)))
    except ValueError:
        limit = 50

    q = OutboundNotice.query
    if client_id:
        q = q.filter_by(client_id=int(client_id))
    if status:
        q = q.filter_by(status=status)
    if channel:
        q = q.filter_by(channel=channel)
    if notice_type:
        q = q.filter_by(notice_type=notice_type)

    rows = q.order_by(OutboundNotice.id.desc()).limit(limit).all()
    return jsonify([notice_to_dict(r) for r in rows])


@bp.post("/run-sweep")
@jwt_required(optional=True)
def run_sweep():
    """Dispara a mano el barrido diario de avisos (vencimientos / mora)."""
    result = queue_due_notices()
    return jsonify({"ok": True, **result})


@bp.post("/whatsapp-check")
@jwt_required(optional=True)
def whatsapp_check():
    try:
        data = ping_credentials()
        return jsonify(data)
    except WhatsAppNotConfigured:
        return jsonify({
            "ok": False,
            "error": "whatsapp_not_configured",
            "message": "Faltan phone_number_id o access_token de WhatsApp.",
        }), 400
    except WhatsAppSendError as e:
        return jsonify({
            "ok": False,
            "error": "whatsapp_check_failed",
            "message": str(e),
            "details": e.payload,
        }), 400
