"""Cliente de SMS Gateway for Android con servidor propio.

API: {servidor}/api/3rdparty/v1
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

import requests
from requests.auth import HTTPBasicAuth

_TIMEOUT = (10, 30)
_OK_STATES = {"Pending", "Processed", "Sent", "Delivered"}
_CLOUD_HOSTS = {"sms-gate.app", "api.sms-gate.app"}
_API_SUFFIX = "/api/3rdparty/v1"


class SmsGateError(Exception):
    def __init__(self, message: str, *, status: int | None = None, uncertain: bool = False):
        super().__init__(message)
        self.message = message
        self.status = status
        # True cuando no se sabe si el teléfono recibió el pedido: no se reintenta a ciegas.
        self.uncertain = uncertain

    @property
    def auth_failed(self) -> bool:
        return self.status in (401, 403)


def normalize_server_url(raw: str) -> str:
    """Devuelve la base de la API del servidor propio, o lanza ValueError."""
    url = (raw or "").strip().rstrip("/")
    if not url:
        raise ValueError("Cargá la URL del servidor de SMS Gateway.")
    if len(url) > 200 or re.search(r"\s", url):
        raise ValueError("La URL del servidor de SMS Gateway no es válida.")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("La URL del servidor tiene que empezar con http:// o https://.")
    if host in _CLOUD_HOSTS or host.endswith(".sms-gate.app"):
        raise ValueError("Usá la URL de tu servidor de SMS Gateway.")
    path = parsed.path.rstrip("/")
    if path in ("", "/"):
        path = _API_SUFFIX
    elif path == "/api":
        path = _API_SUFFIX
    elif path != _API_SUFFIX:
        raise ValueError("La URL del servidor puede ser el dominio o terminar en /api/3rdparty/v1.")
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{host}{port}{path}"


def _body(resp: requests.Response):
    try:
        return resp.json()
    except ValueError:
        return None


def _error_message(resp: requests.Response) -> str:
    body = _body(resp)
    if isinstance(body, dict):
        text = body.get("message") or body.get("error") or ""
        if text:
            return str(text)[:200]
    return (resp.text or "").strip()[:200] or f"HTTP {resp.status_code}"


def _request(method: str, server_url: str, username: str, password: str, path: str, payload: dict | None = None) -> requests.Response:
    base = normalize_server_url(server_url)
    try:
        resp = requests.request(
            method,
            f"{base}{path}",
            auth=HTTPBasicAuth(username, password),
            json=payload,
            timeout=_TIMEOUT,
        )
    except requests.ConnectTimeout as e:
        raise SmsGateError("No se pudo conectar con el servidor de SMS Gateway.") from e
    except requests.RequestException as e:
        raise SmsGateError(f"Se cortó la comunicación con SMS Gateway: {e}"[:400], uncertain=True) from e

    if resp.status_code == 401:
        raise SmsGateError("SMS Gateway rechazó el usuario o la contraseña.", status=401)
    if resp.status_code == 403:
        raise SmsGateError(f"SMS Gateway no autorizó esta operación: {_error_message(resp)}", status=403)
    if resp.status_code == 503:
        raise SmsGateError(
            "El celular no está disponible o la cola del servidor está llena. Revisá que la app esté abierta.",
            status=503,
        )
    if resp.status_code >= 500:
        raise SmsGateError(f"Error de SMS Gateway: {_error_message(resp)}", status=resp.status_code, uncertain=True)
    if resp.status_code >= 400 and resp.status_code != 409:
        raise SmsGateError(_error_message(resp), status=resp.status_code)
    return resp


def _message_id(body) -> str:
    if not isinstance(body, dict):
        return ""
    message_id = str(body.get("id") or "").strip()
    if not message_id or len(message_id) > 64 or any(c.isspace() for c in message_id):
        return ""
    return message_id


def check_credentials(server_url: str, username: str, password: str) -> dict:
    """Lista los celulares de la cuenta. No envía mensajes."""
    resp = _request("GET", server_url, username, password, "/devices")
    devices = _body(resp)
    if not isinstance(devices, list):
        raise SmsGateError("SMS Gateway respondió sin la lista de celulares.", status=resp.status_code)
    active = [d for d in devices if isinstance(d, dict) and not d.get("deletedAt")]
    return {"devices": len(active)}


def send_sms(server_url: str, username: str, password: str, phone: str, message: str, *, message_id: str = "") -> str:
    """Encola un SMS en el celular y devuelve el ID que asigna el servidor."""
    number = phone if phone.startswith("+") else f"+{phone}"
    payload = {
        "textMessage": {"text": message},
        "phoneNumbers": [number],
        "withDeliveryReport": True,
        "ttl": 86400,
    }
    if message_id:
        payload["id"] = message_id[:36]
    resp = _request("POST", server_url, username, password, "/messages", payload)
    if resp.status_code == 409 and message_id:
        existing = _request("GET", server_url, username, password, f"/messages/{message_id[:36]}")
        found = _message_id(_body(existing))
        if found:
            return found
        raise SmsGateError("SMS Gateway ya tenía este mensaje, pero no se pudo confirmar.", status=409, uncertain=True)

    body = _body(resp)
    found = _message_id(body)
    state = str(body.get("state") or "") if isinstance(body, dict) else ""
    if not found:
        raise SmsGateError(
            f"Respuesta inesperada de SMS Gateway: {(resp.text or '')[:200] or 'vacía'}",
            status=resp.status_code,
            uncertain=True,
        )
    if state and state not in _OK_STATES:
        detail = ""
        recipients = body.get("recipients") if isinstance(body, dict) else None
        if isinstance(recipients, list) and recipients and isinstance(recipients[0], dict):
            detail = str(recipients[0].get("error") or "")
        raise SmsGateError(detail or f"SMS Gateway no pudo enviar el mensaje ({state}).", status=resp.status_code)
    return found
