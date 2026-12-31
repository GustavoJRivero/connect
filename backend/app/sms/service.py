"""Configuración, envío de SMS y recordatorios de pago.

Settings (BD):
  sms.enabled            — recordatorios de pago automáticos ("true" / "false")
  sms.portal_alerts      — alertas de seguridad por cambios en el portal
  sms.server_url         — URL del servidor propio; vacío usa SMS_GATEWAY_URL
  sms.username           — usuario que muestra la app SMS Gateway
  sms.token              — contraseña que muestra la app SMS Gateway
  sms.run_hour           — hora local del envío diario
  sms.start_after_days   — días después del vencimiento para el primer aviso
  sms.repeat_days        — cada cuántos días se repite mientras siga la deuda
  sms.max_overdue_days   — deja de avisar si la última factura venció hace más de N días (0 = sin límite)
  sms.weekdays_only      — solo de lunes a viernes
  sms.phone_prefix       — "549" o "54"
  sms.template           — texto del mensaje
  sms.portal_url         — link a las facturas del portal
  sms.support_whatsapp   — WhatsApp para pedir cuenta del portal
  sms.support_email      — email para pedir cuenta del portal
  sms.access_portal      — texto de {acceso} si el cliente tiene cuenta
  sms.access_no_portal   — texto de {acceso} si el cliente no tiene cuenta
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from flask import current_app
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.client import Client
from ..models.client_portal import ClientPortalAccount
from ..models.invoice import Invoice
from ..models.setting import Setting
from ..models.sms_message import SmsMessage
from ..timezone import iso_utc, today_local
from . import smsgate
from .text import PHONE_PREFIXES, normalize_phone, sms_parts, to_gsm

logger = logging.getLogger(__name__)

DEFAULT_TEMPLATE = (
    "Hola {nombre}! Tenes una factura vencida el {fecha_vencimiento} con el importe de {importe}, "
    "recorda abonarla en los proximos dias para evitar cortes del servicio. {acceso}"
)
TEMPLATE_VARS = ("nombre", "importe", "fecha_vencimiento", "facturas", "dias", "acceso", "link")
TEMPLATE_MAX = 450
MESSAGE_MAX = 459  # 3 SMS
NAME_MAX = 40

DEFAULT_SUPPORT_WHATSAPP = "3644-587317"
DEFAULT_SUPPORT_EMAIL = "administracion@connectsrl.ar"
DEFAULT_ACCESS_PORTAL = (
    "Mira tus facturas en {link} ingresando con tu DNI, CUIT o email y tu contrasena. "
    "Si no tenes contrasena, solicitala mediante WhatsApp a nuestro equipo de soporte."
)
DEFAULT_ACCESS_NO_PORTAL = "Para ver tus facturas online, pedi tu cuenta por {contacto}."
ACCESS_VARS = ("link", "whatsapp", "email", "contacto")
ACCESS_MAX = 220

# Estos estados cuentan como aviso hecho para calcular el próximo.
_COUNTED = ("PENDING", "SENT", "UNKNOWN", "SIMULATED")
_MAX_CONSECUTIVE_FAILURES = 5

_run_lock = threading.Lock()


class SmsConfigError(ValueError):
    pass


def get_setting(key: str, default: str = "") -> str:
    row = db.session.get(Setting, key)
    if row is None or row.value is None:
        return default
    value = str(row.value).strip()
    return value if value else default


def set_setting(key: str, value: str) -> None:
    row = db.session.get(Setting, key)
    if row is None:
        db.session.add(Setting(key=key, value=value))
    else:
        row.value = value


def _flag(raw) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _int(key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(get_setting(key, str(default)))
    except ValueError:
        value = default
    return max(lo, min(hi, value))


def sending_disabled() -> bool:
    return _flag(current_app.config.get("SMS_SENDING_DISABLED"))


def token() -> str:
    return get_setting("sms.token")


def username() -> str:
    return get_setting("sms.username")


def server_url() -> str:
    saved = get_setting("sms.server_url")
    raw = saved or str(current_app.config.get("SMS_GATEWAY_URL") or "").strip()
    if not raw:
        return ""
    try:
        return smsgate.normalize_server_url(raw)
    except ValueError:
        return ""


def credentials_ready(cfg: dict | None = None) -> bool:
    return bool(server_url() and username() and token())


# campo: (default, mínimo, máximo, etiqueta)
INT_FIELDS = {
    "run_hour": (10, 0, 23, "La hora de envío"),
    "start_after_days": (1, 1, 90, "Los días hasta el primer aviso"),
    "repeat_days": (7, 1, 90, "La frecuencia de los avisos"),
    "max_overdue_days": (0, 0, 3650, "El límite de días"),
}


def _default_portal_url() -> str:
    from ..portal.mp import _is_local, portal_base_url

    base = portal_base_url().rstrip("/")
    return "" if not base or _is_local(base) else f"{base}/invoices"


def _optional(key: str, default: str) -> str:
    """Como get_setting, pero respeta un valor guardado vacío."""
    row = db.session.get(Setting, key)
    return default if row is None or row.value is None else str(row.value).strip()


BOOL_FIELDS = ("enabled", "weekdays_only", "portal_alerts")


def portal_alerts_enabled() -> bool:
    return _flag(get_setting("sms.portal_alerts", "false"))


def phone_prefix() -> str:
    prefix = get_setting("sms.phone_prefix", "549")
    return prefix if prefix in PHONE_PREFIXES else "549"


def config() -> dict:
    cfg = {
        "enabled": _flag(get_setting("sms.enabled", "false")),
        "portal_alerts": portal_alerts_enabled(),
        "server_url": server_url(),
        "username": username(),
        "password_set": bool(username() and token()),
        "weekdays_only": _flag(get_setting("sms.weekdays_only", "false")),
        "phone_prefix": phone_prefix(),
        "template": get_setting("sms.template", DEFAULT_TEMPLATE),
        "portal_url": get_setting("sms.portal_url") or _default_portal_url(),
        "support_whatsapp": _optional("sms.support_whatsapp", DEFAULT_SUPPORT_WHATSAPP),
        "support_email": _optional("sms.support_email", DEFAULT_SUPPORT_EMAIL),
        "access_portal": get_setting("sms.access_portal", DEFAULT_ACCESS_PORTAL),
        "access_no_portal": get_setting("sms.access_no_portal", DEFAULT_ACCESS_NO_PORTAL),
    }
    for field, (default, lo, hi, _label) in INT_FIELDS.items():
        cfg[field] = _int(f"sms.{field}", default, lo, hi)
    return cfg


def public_config() -> dict:
    cfg = config()
    return {
        **cfg,
        "ready": credentials_ready(cfg),
        "sending_disabled": sending_disabled(),
        "default_template": DEFAULT_TEMPLATE,
        "template_vars": list(TEMPLATE_VARS),
        "default_access_portal": DEFAULT_ACCESS_PORTAL,
        "default_access_no_portal": DEFAULT_ACCESS_NO_PORTAL,
        "access_vars": list(ACCESS_VARS),
        "last_run_date": get_setting("sms.last_run_date") or None,
        "last_run_summary": get_setting("sms.last_run_summary") or None,
    }


def _validate_template(template: str) -> str:
    template = (template or "").strip()
    if not template:
        raise SmsConfigError("Escribí el texto del mensaje.")
    if len(template) > TEMPLATE_MAX:
        raise SmsConfigError(f"El mensaje puede tener hasta {TEMPLATE_MAX} caracteres.")
    unknown = sorted({v for v in re.findall(r"\{([^{}]*)\}", template) if v not in TEMPLATE_VARS})
    if unknown:
        raise SmsConfigError(f"El mensaje usa un dato que no existe: {{{unknown[0]}}}.")
    if not to_gsm(template):
        raise SmsConfigError("El mensaje no tiene caracteres que se puedan enviar por SMS.")
    return template


def _check_length(cfg: dict) -> None:
    # Peor caso razonable de cada dato, para que el mensaje no supere 3 SMS.
    link = _link(cfg)
    access = max(access_text(cfg, True), access_text(cfg, False), key=len)
    worst = {"nombre": "x" * NAME_MAX, "importe": "$9.999.999,99", "facturas": "99",
             "fecha_vencimiento": "00/00/0000", "dias": "999", "acceso": access, "link": link}
    filled = to_gsm(re.sub(r"\{(\w+)\}", lambda m: worst.get(m.group(1), m.group(0)), cfg["template"]))
    if len(filled) > MESSAGE_MAX:
        raise SmsConfigError("El mensaje es demasiado largo: puede ocupar hasta 3 SMS.")


def apply_overrides(cfg: dict, data: dict) -> dict:
    """Valida los campos recibidos y devuelve la configuración resultante."""
    out = dict(cfg)
    for field, (_default, lo, hi, label) in INT_FIELDS.items():
        if field in data:
            try:
                value = int(data[field])
            except (TypeError, ValueError):
                raise SmsConfigError(f"{label} tiene que ser un número.")
            if value < lo or value > hi:
                raise SmsConfigError(f"{label} tiene que estar entre {lo} y {hi}.")
            out[field] = value
    for field in BOOL_FIELDS:
        if field in data:
            out[field] = data[field] is True or _flag(data[field])
    if "server_url" in data:
        raw_url = str(data["server_url"] or "").strip()
        if raw_url:
            try:
                out["server_url"] = smsgate.normalize_server_url(raw_url)
            except ValueError as e:
                raise SmsConfigError(str(e)) from e
        else:
            out["server_url"] = ""
    if "username" in data:
        user = str(data["username"] or "").strip()
        if user and (len(user) > 64 or re.search(r"\s", user)):
            raise SmsConfigError("El usuario de SMS Gateway no es válido.")
        out["username"] = user
    if "phone_prefix" in data:
        prefix = str(data["phone_prefix"] or "").strip()
        if prefix not in PHONE_PREFIXES:
            raise SmsConfigError("El prefijo del teléfono tiene que ser 549 o 54.")
        out["phone_prefix"] = prefix
    if "template" in data:
        out["template"] = _validate_template(str(data["template"] or ""))
    if "portal_url" in data:
        url = str(data["portal_url"] or "").strip()
        if url and not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?", url):
            raise SmsConfigError("El link del portal tiene que empezar con https://.")
        if len(url) > 120:
            raise SmsConfigError("El link del portal es demasiado largo.")
        out["portal_url"] = url
    if "support_whatsapp" in data:
        wa = str(data["support_whatsapp"] or "").strip()
        if wa and not re.fullmatch(r"[0-9 +()-]{6,25}", wa):
            raise SmsConfigError("El WhatsApp de soporte no es válido.")
        out["support_whatsapp"] = wa
    if "support_email" in data:
        email = str(data["support_email"] or "").strip()
        if email and (len(email) > 80 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)):
            raise SmsConfigError("El email de soporte no es válido.")
        out["support_email"] = email
    if "access_portal" in data:
        out["access_portal"] = _validate_access(str(data["access_portal"] or ""), "clientes con cuenta")
    if "access_no_portal" in data:
        out["access_no_portal"] = _validate_access(str(data["access_no_portal"] or ""), "clientes sin cuenta")
    access_blob = f"{out.get('access_portal', '')} {out.get('access_no_portal', '')}"
    needs_contact = "{acceso}" in out["template"] and (
        "{contacto}" in access_blob or "{whatsapp}" in access_blob or "{email}" in access_blob
    )
    if needs_contact and not (out["support_whatsapp"] or out["support_email"]):
        raise SmsConfigError("Cargá un WhatsApp o un email de soporte para los clientes sin cuenta.")
    if "{acceso}" in out["template"] and "{whatsapp}" in out.get("access_portal", "") and not out["support_whatsapp"]:
        raise SmsConfigError("Cargá el WhatsApp de soporte: el texto de clientes con cuenta lo usa.")
    if out["max_overdue_days"] and out["max_overdue_days"] < out["start_after_days"]:
        raise SmsConfigError("El límite de días no puede ser menor que los días hasta el primer aviso.")
    _check_length(out)
    return out


def save_config(data: dict) -> None:
    previous_user = username()
    cfg = apply_overrides(config(), data)
    new_password = str(data.get("password") or "").strip()
    if new_password:
        if len(new_password) > 200 or re.search(r"\s", new_password):
            raise SmsConfigError("La contraseña de SMS Gateway no tiene un formato válido.")
        set_setting("sms.token", new_password)
    if "server_url" in data:
        set_setting("sms.server_url", cfg["server_url"])
    if "username" in data:
        set_setting("sms.username", cfg["username"])
    if cfg.get("username") and cfg["username"] != previous_user and not new_password:
        db.session.rollback()
        raise SmsConfigError("Cargá la contraseña de SMS Gateway.")
    if cfg.get("username") and not token():
        db.session.rollback()
        raise SmsConfigError("Cargá la contraseña de SMS Gateway.")
    if (cfg["enabled"] or cfg["portal_alerts"]) and not sending_disabled() and not credentials_ready(cfg):
        db.session.rollback()
        raise SmsConfigError("Cargá la URL del servidor, el usuario y la contraseña antes de activar el envío.")
    uses_link = "{acceso}" in cfg["template"] or "{link}" in cfg["template"]
    if cfg["enabled"] and not sending_disabled() and uses_link and not cfg["portal_url"]:
        db.session.rollback()
        raise SmsConfigError("Cargá el link del portal antes de activar el envío.")

    for field in (*INT_FIELDS, "phone_prefix", "template",
                  "portal_url", "support_whatsapp", "support_email",
                  "access_portal", "access_no_portal"):
        set_setting(f"sms.{field}", str(cfg[field]))
    for field in BOOL_FIELDS:
        set_setting(f"sms.{field}", "true" if cfg[field] else "false")
    db.session.commit()


def money(value: Decimal) -> str:
    text = f"{Decimal(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if text.endswith(",00"):
        text = text[:-3]
    return f"${text}"


@dataclass
class Debt:
    client: Client
    amount: Decimal
    invoices: int
    oldest: date
    newest: date
    has_portal: bool = False


def _link(cfg: dict) -> str:
    return cfg.get("portal_url") or "https://tu-dominio/invoices"


def _contacts(cfg: dict) -> str:
    contacts = []
    if cfg.get("support_whatsapp"):
        contacts.append(f"WhatsApp al {cfg['support_whatsapp']}")
    if cfg.get("support_email"):
        contacts.append(f"email a {cfg['support_email']}")
    return " o ".join(contacts)


def access_text(cfg: dict, has_portal: bool) -> str:
    """Cómo entrar al portal, o cómo pedir una cuenta si el cliente no tiene."""
    template = cfg.get("access_portal" if has_portal else "access_no_portal") or ""
    values = {
        "link": _link(cfg),
        "whatsapp": cfg.get("support_whatsapp") or "",
        "email": cfg.get("support_email") or "",
        "contacto": _contacts(cfg),
    }
    return to_gsm(re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), template))


def _validate_access(raw: str, label: str) -> str:
    text = (raw or "").strip()
    if not text:
        raise SmsConfigError(f"Escribí el texto de {label}.")
    if len(text) > ACCESS_MAX:
        raise SmsConfigError(f"El texto de {label} puede tener hasta {ACCESS_MAX} caracteres.")
    unknown = sorted({v for v in re.findall(r"\{([^{}]*)\}", text) if v not in ACCESS_VARS})
    if unknown:
        raise SmsConfigError(f"El texto de {label} usa un dato que no existe: {{{unknown[0]}}}.")
    if not to_gsm(text):
        raise SmsConfigError(f"El texto de {label} no tiene caracteres que se puedan enviar por SMS.")
    return text


def render(template: str, *, name: str, amount: Decimal, invoices: int, due: date, today: date,
           cfg: dict, has_portal: bool) -> str:
    values = {
        "nombre": to_gsm(name)[:NAME_MAX].strip(),
        "importe": money(amount),
        "facturas": str(invoices),
        "fecha_vencimiento": due.strftime("%d/%m/%Y"),
        "dias": str((today - due).days),
        "acceso": access_text(cfg, has_portal),
        "link": _link(cfg),
    }

    def fill() -> str:
        return to_gsm(re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), m.group(0)), template))

    body = fill()
    if len(body) > MESSAGE_MAX and "{nombre}" in template:
        excess = (len(body) - MESSAGE_MAX + template.count("{nombre}") - 1) // template.count("{nombre}")
        values["nombre"] = values["nombre"][: max(0, len(values["nombre"]) - excess)].strip()
        body = fill()
    return body[:MESSAGE_MAX].strip()


def example_message(cfg: dict, has_portal: bool = True) -> str:
    today = today_local()
    return render(
        cfg["template"],
        name="Juan Perez",
        amount=Decimal("28000"),
        invoices=1,
        due=today - timedelta(days=3),
        today=today,
        cfg=cfg,
        has_portal=has_portal,
    )


def _debts(today: date, client_id: int | None = None) -> list[Debt]:
    q = (
        db.session.query(
            Invoice.client_id,
            func.sum(Invoice.total - Invoice.paid_total),
            func.count(Invoice.id),
            func.min(Invoice.due_date),
            func.max(Invoice.due_date),
        )
        .filter(Invoice.status == "ISSUED")
        .filter(Invoice.is_deleted.is_(False))
        .filter(Invoice.converted_to_invoice_id.is_(None))
        .filter(Invoice.due_date.isnot(None))
        .filter(Invoice.due_date < today)
        .filter(Invoice.paid_total < Invoice.total)
    )
    if client_id is not None:
        q = q.filter(Invoice.client_id == client_id)
    rows = q.group_by(Invoice.client_id).all()
    if not rows:
        return []

    clients = {
        c.id: c
        for c in Client.query.filter(
            Client.id.in_([r[0] for r in rows]),
            Client.is_active.is_(True),
            Client.status == "ACTIVE",
        ).all()
    }
    with_portal = {
        r[0]
        for r in db.session.query(ClientPortalAccount.client_id)
        .filter(ClientPortalAccount.client_id.in_(list(clients)), ClientPortalAccount.is_enabled.is_(True))
        .all()
    } if clients else set()
    debts = []
    for cid, total, count, oldest, newest in rows:
        client = clients.get(cid)
        if client is None:
            continue
        amount = Decimal(total) - Decimal(client.credit_balance or 0)
        if amount > 0:
            debts.append(Debt(client, amount, int(count), oldest, newest, cid in with_portal))
    debts.sort(key=lambda d: d.client.id)
    return debts


def _in_window(debt: Debt, cfg: dict, today: date) -> bool:
    if (today - debt.oldest).days < cfg["start_after_days"]:
        return False
    limit = cfg["max_overdue_days"]
    return not limit or (today - debt.newest).days <= limit


def _recently_notified(cfg: dict, today: date) -> set[int]:
    """Respetar la frecuencia de cobranza de días anteriores. Hoy se compara el texto."""
    since = today - timedelta(days=cfg["repeat_days"] - 1)
    rows = (
        db.session.query(SmsMessage.client_id)
        .filter(SmsMessage.kind == "REMINDER", SmsMessage.client_id.isnot(None))
        .filter(SmsMessage.send_date >= since, SmsMessage.send_date < today, SmsMessage.status.in_(_COUNTED))
        .distinct()
        .all()
    )
    return {r[0] for r in rows}


def _messages_today(today: date) -> set[tuple[int, str]]:
    rows = (
        db.session.query(SmsMessage.client_id, SmsMessage.dedup_body)
        .filter(SmsMessage.send_date == today, SmsMessage.client_id.isnot(None), SmsMessage.dedup_body.isnot(None))
    )
    return {(cid, body) for cid, body in rows}


def reserve_message(msg: SmsMessage) -> bool:
    """Reservar antes de encolar o enviar. El índice también cubre solicitudes simultáneas."""
    db.session.add(msg)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        duplicate = SmsMessage.query.filter_by(
            client_id=msg.client_id, send_date=msg.send_date, dedup_body=msg.body,
        ).first()
        if not duplicate:
            raise
        return False
    return True


def _body(debt: Debt, cfg: dict, today: date) -> str:
    return render(
        cfg["template"],
        name=debt.client.full_name,
        amount=debt.amount,
        invoices=debt.invoices,
        due=debt.oldest,
        today=today,
        cfg=cfg,
        has_portal=debt.has_portal,
    )


def preview(cfg: dict, today: date | None = None) -> dict:
    today = today or today_local()
    notified = _recently_notified(cfg, today)
    sent_today = _messages_today(today)
    pending, invalid = [], []
    waiting = 0
    for debt in _debts(today):
        if not _in_window(debt, cfg, today):
            continue
        if debt.client.id in notified:
            waiting += 1
            continue
        body = _body(debt, cfg, today)
        if (debt.client.id, body) in sent_today:
            waiting += 1
            continue
        phone = normalize_phone(debt.client.phone, cfg["phone_prefix"])
        item = {
            "client_id": debt.client.id,
            "client_name": debt.client.full_name,
            "amount": str(debt.amount),
            "invoices": debt.invoices,
            "due_date": debt.oldest.isoformat(),
            "has_portal": debt.has_portal,
        }
        if phone:
            pending.append({**item, "phone": phone, "body": body})
        else:
            invalid.append({**item, "phone": debt.client.phone or ""})
    example = example_message(cfg)
    return {
        "date": today.isoformat(),
        "pending_count": len(pending),
        "invalid_count": len(invalid),
        "waiting_count": waiting,
        "with_portal_count": sum(1 for p in pending if p["has_portal"]),
        "sms_count": sum(sms_parts(p["body"]) for p in pending),
        "pending": pending[:100],
        "invalid": invalid[:100],
        "example": example,
        "example_parts": sms_parts(example),
    }


def deliver(msg: SmsMessage) -> smsgate.SmsGateError | None:
    if sending_disabled():
        msg.status = "SIMULATED"
        db.session.commit()
        return None
    try:
        msg.provider_id = smsgate.send_sms(
            server_url(),
            username(),
            token(),
            msg.phone,
            msg.body,
            message_id=f"connect-sms-{msg.id}",
        )
        msg.status = "SENT"
        error = None
    except smsgate.SmsGateError as e:
        msg.status = "UNKNOWN" if e.uncertain else "FAILED"
        msg.error = e.message[:500]
        error = e
    db.session.commit()
    return error


MESSAGE_FIELDS = (
    "template", "portal_url", "support_whatsapp", "support_email",
    "access_portal", "access_no_portal",
)


def send_test(raw_phone: str, overrides: dict | None = None, has_portal: bool = True) -> SmsMessage:
    cfg = config()
    if not sending_disabled() and not credentials_ready(cfg):
        raise SmsConfigError("Guardá primero la URL del servidor, el usuario y la contraseña.")
    phone = normalize_phone(raw_phone, cfg["phone_prefix"])
    if not phone:
        raise SmsConfigError("Ingresá un celular con código de área, por ejemplo 3644123456.")
    shown = apply_overrides(cfg, {k: v for k, v in (overrides or {}).items() if k in MESSAGE_FIELDS})
    msg = SmsMessage(
        send_date=today_local(),
        kind="TEST",
        phone=phone,
        body=example_message(shown, has_portal),
        status="PENDING",
    )
    db.session.add(msg)
    db.session.commit()
    deliver(msg)
    return msg


def run_reminders(today: date | None = None) -> dict:
    """Envía los recordatorios que corresponden hoy."""
    if not _run_lock.acquire(blocking=False):
        return {"skipped": "running"}
    try:
        today = today or today_local()
        cfg = config()
        result = {"sent": 0, "failed": 0, "invalid_phone": 0, "aborted": None}
        if not cfg["enabled"]:
            return {**result, "skipped": "disabled"}
        if not sending_disabled() and not credentials_ready(cfg):
            return {**result, "skipped": "missing_credentials"}
        uses_link = "{acceso}" in cfg["template"] or "{link}" in cfg["template"]
        if not sending_disabled() and uses_link and not cfg["portal_url"]:
            return {**result, "skipped": "missing_link"}

        notified = _recently_notified(cfg, today)
        sent_today = _messages_today(today)
        client_ids = [
            d.client.id for d in _debts(today)
            if _in_window(d, cfg, today) and d.client.id not in notified
            and (d.client.id, _body(d, cfg, today)) not in sent_today
        ]
        consecutive = 0
        for cid in client_ids:
            db.session.commit()  # transacción nueva para ver pagos y cambios recientes
            if not _flag(get_setting("sms.enabled", "false")):
                result["aborted"] = "Se desactivó el envío."
                break
            # Se relee la deuda por si el cliente pagó mientras corría el envío.
            fresh = _debts(today, cid)
            if not fresh or not _in_window(fresh[0], cfg, today):
                continue
            debt = fresh[0]
            phone = normalize_phone(debt.client.phone, cfg["phone_prefix"])
            if not phone:
                result["invalid_phone"] += 1
                continue

            msg = SmsMessage(
                send_date=today,
                client_id=cid,
                client_name=(debt.client.full_name or "")[:200],
                kind="REMINDER",
                phone=phone,
                body=_body(debt, cfg, today),
                amount=debt.amount,
                status="PENDING",
            )
            if not reserve_message(msg):
                continue
            db.session.commit()

            error = deliver(msg)
            if error is None:
                result["sent"] += 1
                consecutive = 0
                continue
            result["failed"] += 1
            consecutive += 1
            if error.auth_failed or consecutive >= _MAX_CONSECUTIVE_FAILURES:
                result["aborted"] = error.message
                break
        return result
    finally:
        _run_lock.release()


def summarize(result: dict) -> str:
    if result.get("skipped") == "missing_credentials":
        return "No se envió: falta la URL del servidor, el usuario o la contraseña."
    if result.get("skipped") == "missing_link":
        return "No se envió: falta el link del portal."
    verb = "simulados" if sending_disabled() else "enviados"
    parts = [f"{result.get('sent', 0)} {verb}"]
    if result.get("failed"):
        parts.append(f"{result['failed']} con error")
    if result.get("invalid_phone"):
        parts.append(f"{result['invalid_phone']} sin teléfono válido")
    text = ", ".join(parts)
    if result.get("aborted"):
        text += f". Se detuvo: {result['aborted']}"
    return text


def message_dict(m: SmsMessage) -> dict:
    return {
        "id": m.id,
        "created_at": iso_utc(m.created_at),
        "client_id": m.client_id,
        "client_name": m.client_name,
        "kind": m.kind,
        "phone": m.phone,
        "body": m.body,
        "amount": str(m.amount) if m.amount is not None else None,
        "status": m.status,
        "provider_id": m.provider_id,
        "error": m.error,
    }
