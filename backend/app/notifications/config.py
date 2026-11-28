"""Lectura de settings de avisos y WhatsApp Cloud API."""

from __future__ import annotations

from dataclasses import dataclass

from ..models.setting import Setting
from .templates import DEFAULT_TEMPLATE_NAMES

NOTICE_TYPES = (
    "INVOICE_ISSUED",
    "DUE_SOON",
    "OVERDUE",
    "SERVICE_CUT",
    "PAYMENT_RECEIVED",
)


def _get(key: str, default: str = "") -> str:
    s = Setting.query.get(key)
    if s is None or s.value is None:
        return default
    return str(s.value).strip()


def _flag(raw: str | None, default: bool = False) -> bool:
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _int(raw: str | None, default: int) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class NotificationsConfig:
    enabled: bool
    email_enabled: bool
    whatsapp_enabled: bool
    due_soon_days: int
    overdue_after_days: int
    types: dict[str, bool]


@dataclass(frozen=True)
class WhatsAppConfig:
    enabled: bool
    phone_number_id: str
    access_token: str
    api_version: str
    template_language: str
    templates: dict[str, str]

    @property
    def configured(self) -> bool:
        return bool(self.phone_number_id and self.access_token)


def notifications_config() -> NotificationsConfig:
    types = {}
    for t in NOTICE_TYPES:
        key = f"notifications.type.{t.lower()}"
        types[t] = _flag(_get(key, "true"), True)
    return NotificationsConfig(
        enabled=_flag(_get("notifications.enabled", "false")),
        email_enabled=_flag(_get("notifications.email_enabled", "true"), True),
        whatsapp_enabled=_flag(_get("notifications.whatsapp_enabled", "true"), True),
        due_soon_days=max(0, min(30, _int(_get("notifications.due_soon_days", "2"), 2))),
        overdue_after_days=max(0, min(30, _int(_get("notifications.overdue_after_days", "1"), 1))),
        types=types,
    )


def whatsapp_config() -> WhatsAppConfig:
    templates = {}
    for t in NOTICE_TYPES:
        key = f"whatsapp.template.{t.lower()}"
        templates[t] = _get(key, DEFAULT_TEMPLATE_NAMES[t]) or DEFAULT_TEMPLATE_NAMES[t]
    return WhatsAppConfig(
        enabled=_flag(_get("whatsapp.enabled", "false")),
        phone_number_id=_get("whatsapp.phone_number_id"),
        access_token=_get("whatsapp.access_token"),
        api_version=_get("whatsapp.api_version", "v21.0") or "v21.0",
        template_language=_get("whatsapp.template_language", "es_AR") or "es_AR",
        templates=templates,
    )
