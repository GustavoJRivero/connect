"""Cliente de la API de SMS de BroadNet (https://www.broadnet.me/developers/api)."""
from __future__ import annotations

import json

import requests

BASE_URL = "https://api.broadnet.me"
_TIMEOUT = (10, 30)


class BroadnetError(Exception):
    def __init__(self, message: str, *, status: int | None = None, uncertain: bool = False):
        super().__init__(message)
        self.message = message
        self.status = status
        # True cuando no se sabe si BroadNet aceptó el mensaje: no se reintenta.
        self.uncertain = uncertain

    @property
    def auth_failed(self) -> bool:
        return self.status in (401, 403)


def _error_text(resp: requests.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        text = body.get("message") or body.get("error") or ""
        code = body.get("errorCode")
        if text:
            return f"{text} ({code})" if code else str(text)
    return (resp.text or "").strip()[:200] or f"HTTP {resp.status_code}"


def _post(token: str, path: str, payload: dict) -> requests.Response:
    try:
        resp = requests.post(
            f"{BASE_URL}{path}",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=_TIMEOUT,
        )
    except requests.ConnectTimeout as e:
        raise BroadnetError("No se pudo conectar con BroadNet.") from e
    except requests.RequestException as e:
        raise BroadnetError(f"Se cortó la comunicación con BroadNet: {e}"[:400], uncertain=True) from e

    if resp.status_code == 401:
        raise BroadnetError("BroadNet rechazó el token.", status=401)
    if resp.status_code == 403:
        raise BroadnetError(f"El token no tiene permiso para esta operación: {_error_text(resp)}", status=403)
    if resp.status_code >= 500:
        raise BroadnetError(f"Error de BroadNet: {_error_text(resp)}", status=resp.status_code, uncertain=True)
    if resp.status_code >= 400:
        raise BroadnetError(_error_text(resp), status=resp.status_code)
    return resp


def send_sms(token: str, sender_id: str, phone: str, message: str, campaign: str = "") -> str:
    """Envía un SMS y devuelve el ID que asigna BroadNet."""
    payload = {
        "senderId": sender_id,
        "destinationNumber": phone,
        "message": message,
        "messageType": "TEXT",
    }
    if campaign:
        payload["campaignName"] = campaign
    resp = _post(token, "/sms/sendSms", payload)

    raw = (resp.text or "").strip()
    try:
        body = json.loads(raw) if raw else None
    except ValueError:
        body = raw
    if isinstance(body, dict):
        body = body.get("messageId") or body.get("id") or body.get("message_id")
    message_id = str(body).strip() if isinstance(body, (str, int)) else ""
    if not message_id or len(message_id) > 64 or any(c.isspace() for c in message_id):
        raise BroadnetError(
            f"Respuesta inesperada de BroadNet: {raw[:200] or 'vacía'}",
            status=resp.status_code,
            uncertain=True,
        )
    return message_id


def check_token(token: str) -> None:
    """Valida el token con /sms/identify, que no envía mensajes."""
    _post(token, "/sms/identify", {"message": "Prueba de conexion"})
