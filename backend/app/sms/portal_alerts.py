"""Alertas del portal. El gateway se contacta desde el worker, no desde la petición."""
import logging
from enum import Enum

from ..extensions import db
from ..models.client import Client
from ..models.sms_message import SmsMessage
from ..tasks.queue import JOB_PORTAL_SMS, enqueue_job
from ..timezone import today_local
from . import service
from .text import normalize_phone, to_gsm

logger = logging.getLogger(__name__)


class PortalEvent(Enum):
    PASSWORD = "Se cambio la clave de acceso al portal"
    WIFI_24 = "Se actualizo la configuracion del WiFi de 2.4 GHz"
    WIFI_5 = "Se actualizo la configuracion del WiFi de 5 GHz"
    REBOOT = "Se solicito el reinicio de tu router"
    COMPLAINT = "Se registro un reclamo"
    PAYMENT = "Se acredito un pago de Mercado Pago"


def notify_portal_change(client_id: int, event: PortalEvent) -> None:
    """Llamar solo después de confirmar el cambio. Nunca incluir campos del formulario."""
    try:
        if not service.portal_alerts_enabled():
            return
        client = db.session.get(Client, client_id)
        if not client:
            return
        phone = normalize_phone(client.phone, service.phone_prefix())
        msg = SmsMessage(
            client_id=client_id,
            client_name=client.full_name,
            send_date=today_local(),
            kind="PORTAL",
            phone=phone or "",
            body=to_gsm(
                f"Connect - Portal: {event.value}. "
                "Si no fuiste vos, contacta a soporte de inmediato."
            ),
            status="PENDING",
        )
        if not phone:
            msg.status, msg.error = "FAILED", "El cliente no tiene un celular válido."
        elif service.sending_disabled():
            msg.status = "SIMULATED"
        if not service.reserve_message(msg):
            return
        if msg.status == "PENDING":
            # El mensaje y el job se confirman juntos; la cola solo contiene el ID.
            enqueue_job(job_type=JOB_PORTAL_SMS, payload={"message_id": msg.id})
            return
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("No se pudo registrar la alerta SMS %s del cliente %s", event.name, client_id)


def deliver_portal_alert(message_id: int) -> dict:
    # Un job recuperado por timeout no debe repetir un envío ya procesado o incierto.
    msg = SmsMessage.query.filter_by(id=message_id, kind="PORTAL").with_for_update().first()
    if not msg or msg.status != "PENDING":
        return {"status": "skipped"}
    client = db.session.get(Client, msg.client_id)
    if not service.portal_alerts_enabled():
        msg.error = "Se desactivaron los avisos del portal antes del envío."
    elif not client or normalize_phone(client.phone, service.phone_prefix()) != msg.phone:
        msg.error = "Cambió el celular registrado antes del envío."
    elif not service.sending_disabled() and not service.credentials_ready():
        msg.error = "Falta configurar SMS Gateway."
    if msg.error:
        msg.status = "FAILED"
        db.session.commit()
    else:
        service.deliver(msg)
    return {"status": msg.status}
