"""
Plantillas Utility para WhatsApp Cloud API (Meta).

Categoría: UTILITY / idioma: es_AR
Reglas que Meta mira: datos concretos de la cuenta, tono informativo,
sin descuentos ni urgencias inventadas.

Al crearlas en Meta Business Manager, pegá header/body/footer tal cual
y cargá los ejemplos de variables. Los botones URL van fijos al portal
(no hace falta mandarlos en cada envío).
"""

from __future__ import annotations

from typing import Any

# Nombres que el sistema manda por defecto (settings whatsapp.template.*).
DEFAULT_TEMPLATE_NAMES = {
    "INVOICE_ISSUED": "connect_factura_disponible",
    "DUE_SOON": "connect_recordatorio_vencimiento",
    "OVERDUE": "connect_factura_pendiente",
    "SERVICE_CUT": "connect_servicio_suspendido",
    "PAYMENT_RECEIVED": "connect_pago_acreditado",
}

# Orden de {{1}}, {{2}}, … que arma `content.build_context`.
PARAM_KEYS = {
    "INVOICE_ISSUED": ["nombre", "comprobante", "monto", "vencimiento"],
    "DUE_SOON": ["nombre", "comprobante", "monto", "vencimiento"],
    "OVERDUE": ["nombre", "comprobante", "monto", "vencimiento"],
    "SERVICE_CUT": ["nombre", "deuda"],
    "PAYMENT_RECEIVED": ["nombre", "monto"],
}

TEMPLATES: dict[str, dict[str, Any]] = {
    "INVOICE_ISSUED": {
        "name": DEFAULT_TEMPLATE_NAMES["INVOICE_ISSUED"],
        "category": "UTILITY",
        "language": "es_AR",
        "header": "Factura disponible",
        "body": (
            "Hola {{1}}, ya está disponible tu factura {{2}} del servicio de internet "
            "por ${{3}}. El vencimiento es el {{4}}. "
            "Si ya la abonaste, no tenés que hacer nada."
        ),
        "footer": "Mensaje automático de tu proveedor de internet",
        "buttons": [
            {"type": "URL", "text": "Ir al portal", "url": "https://TU-PORTAL.example/"},
            {"type": "QUICK_REPLY", "text": "Ya pagué"},
        ],
        "examples": {
            "1": "María",
            "2": "X 00002-00000123",
            "3": "18.150,00",
            "4": "10/12/2026",
        },
        "params": PARAM_KEYS["INVOICE_ISSUED"],
    },
    "DUE_SOON": {
        "name": DEFAULT_TEMPLATE_NAMES["DUE_SOON"],
        "category": "UTILITY",
        "language": "es_AR",
        "header": "Recordatorio de vencimiento",
        "body": (
            "Hola {{1}}, te recordamos que la factura {{2}} por ${{3}} vence el {{4}}. "
            "Podés abonarla desde el portal de clientes. "
            "Si ya la pagaste, ignorá este mensaje."
        ),
        "footer": "Mensaje automático de tu proveedor de internet",
        "buttons": [
            {"type": "URL", "text": "Pagar factura", "url": "https://TU-PORTAL.example/"},
            {"type": "QUICK_REPLY", "text": "Ya pagué"},
        ],
        "examples": {
            "1": "María",
            "2": "X 00002-00000123",
            "3": "18.150,00",
            "4": "10/12/2026",
        },
        "params": PARAM_KEYS["DUE_SOON"],
    },
    "OVERDUE": {
        "name": DEFAULT_TEMPLATE_NAMES["OVERDUE"],
        "category": "UTILITY",
        "language": "es_AR",
        "header": "Factura pendiente",
        "body": (
            "Hola {{1}}, la factura {{2}} por ${{3}} figura vencida desde el {{4}}. "
            "Según las condiciones del servicio, la cuenta puede suspenderse si el pago "
            "sigue pendiente. Podés regularizarla desde el portal de clientes."
        ),
        "footer": "Mensaje automático de tu proveedor de internet",
        "buttons": [
            {"type": "URL", "text": "Regularizar pago", "url": "https://TU-PORTAL.example/"},
            {"type": "QUICK_REPLY", "text": "Ya pagué"},
            {"type": "QUICK_REPLY", "text": "Necesito ayuda"},
        ],
        "examples": {
            "1": "María",
            "2": "X 00002-00000123",
            "3": "18.150,00",
            "4": "10/12/2026",
        },
        "params": PARAM_KEYS["OVERDUE"],
    },
    "SERVICE_CUT": {
        "name": DEFAULT_TEMPLATE_NAMES["SERVICE_CUT"],
        "category": "UTILITY",
        "language": "es_AR",
        "header": "Servicio suspendido",
        "body": (
            "Hola {{1}}, tu servicio de internet quedó suspendido por falta de pago. "
            "El saldo pendiente es ${{2}}. "
            "Cuando se acredite el pago, la reconexión se procesa en forma automática."
        ),
        "footer": "Mensaje automático de tu proveedor de internet",
        "buttons": [
            {"type": "URL", "text": "Pagar ahora", "url": "https://TU-PORTAL.example/"},
            {"type": "QUICK_REPLY", "text": "Necesito ayuda"},
        ],
        "examples": {
            "1": "María",
            "2": "18.150,00",
        },
        "params": PARAM_KEYS["SERVICE_CUT"],
    },
    "PAYMENT_RECEIVED": {
        "name": DEFAULT_TEMPLATE_NAMES["PAYMENT_RECEIVED"],
        "category": "UTILITY",
        "language": "es_AR",
        "header": "Pago acreditado",
        "body": (
            "Hola {{1}}, registramos tu pago de ${{2}}. Gracias. "
            "Si el servicio estaba suspendido, la reconexión puede demorar unos minutos."
        ),
        "footer": "Mensaje automático de tu proveedor de internet",
        "buttons": [
            {"type": "QUICK_REPLY", "text": "Gracias"},
        ],
        "examples": {
            "1": "María",
            "2": "18.150,00",
        },
        "params": PARAM_KEYS["PAYMENT_RECEIVED"],
    },
}


def templates_for_api() -> list[dict[str, Any]]:
    """Lista lista para el panel / meta endpoint."""
    out = []
    for notice_type, tpl in TEMPLATES.items():
        out.append({
            "notice_type": notice_type,
            "name": tpl["name"],
            "category": tpl["category"],
            "language": tpl["language"],
            "header": tpl["header"],
            "body": tpl["body"],
            "footer": tpl["footer"],
            "buttons": tpl["buttons"],
            "examples": tpl["examples"],
            "params": tpl["params"],
        })
    return out
