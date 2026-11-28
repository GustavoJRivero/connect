"""Cliente de WhatsApp Cloud API (Meta) para plantillas aprobadas."""

from __future__ import annotations

import logging
from typing import Any

import requests

from .config import WhatsAppConfig, whatsapp_config
from .phone import to_whatsapp_e164

logger = logging.getLogger(__name__)


class WhatsAppNotConfigured(RuntimeError):
    pass


class WhatsAppSendError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, payload: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


def _cfg(cfg: WhatsAppConfig | None = None) -> WhatsAppConfig:
    return cfg or whatsapp_config()


def whatsapp_ready(cfg: WhatsAppConfig | None = None) -> bool:
    c = _cfg(cfg)
    return bool(c.enabled and c.configured)


def send_template(
    *,
    to_phone: str,
    template_name: str,
    language: str | None = None,
    body_params: list[str] | None = None,
    cfg: WhatsAppConfig | None = None,
) -> dict[str, Any]:
    """
    Envía una plantilla aprobada.
    `body_params` se mapean en orden a {{1}}, {{2}}, ... del body de la plantilla.
    """
    c = _cfg(cfg)
    if not c.configured:
        raise WhatsAppNotConfigured("whatsapp_not_configured")

    e164 = to_whatsapp_e164(to_phone)
    if not e164:
        raise WhatsAppSendError("invalid_phone")

    components: list[dict[str, Any]] = []
    if body_params:
        components.append(
            {
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)} for p in body_params],
            }
        )

    url = f"https://graph.facebook.com/{c.api_version}/{c.phone_number_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": e164,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language or c.template_language},
            **({"components": components} if components else {}),
        },
    }
    headers = {
        "Authorization": f"Bearer {c.access_token}",
        "Content-Type": "application/json",
    }

    try:
        r = requests.post(url, headers=headers, json=payload, timeout=20)
    except requests.RequestException as e:
        raise WhatsAppSendError(f"request_failed: {e}") from e

    try:
        data = r.json() if r.content else {}
    except ValueError:
        data = {"raw": (r.text or "")[:500]}

    if r.status_code >= 400:
        err = (data.get("error") or {}) if isinstance(data, dict) else {}
        msg = err.get("message") or err.get("error_user_msg") or f"http_{r.status_code}"
        raise WhatsAppSendError(str(msg), status_code=r.status_code, payload=data)

    messages = (data.get("messages") or []) if isinstance(data, dict) else []
    message_id = None
    if messages and isinstance(messages[0], dict):
        message_id = messages[0].get("id")

    return {
        "ok": True,
        "to": e164,
        "message_id": message_id,
        "response": data,
        "request": {"template": template_name, "language": language or c.template_language, "body_params": body_params or []},
    }


def ping_credentials(cfg: WhatsAppConfig | None = None) -> dict[str, Any]:
    """Consulta el número de negocio para validar token + phone_number_id."""
    c = _cfg(cfg)
    if not c.configured:
        raise WhatsAppNotConfigured("whatsapp_not_configured")

    url = f"https://graph.facebook.com/{c.api_version}/{c.phone_number_id}"
    try:
        r = requests.get(
            url,
            headers={"Authorization": f"Bearer {c.access_token}"},
            params={"fields": "display_phone_number,verified_name,quality_rating"},
            timeout=15,
        )
    except requests.RequestException as e:
        raise WhatsAppSendError(f"request_failed: {e}") from e

    try:
        data = r.json() if r.content else {}
    except ValueError:
        data = {"raw": (r.text or "")[:500]}

    if r.status_code >= 400:
        err = (data.get("error") or {}) if isinstance(data, dict) else {}
        msg = err.get("message") or f"http_{r.status_code}"
        raise WhatsAppSendError(str(msg), status_code=r.status_code, payload=data)

    return {
        "ok": True,
        "display_phone_number": data.get("display_phone_number"),
        "verified_name": data.get("verified_name"),
        "quality_rating": data.get("quality_rating"),
        "phone_number_id": c.phone_number_id,
    }
