"""Normalización de teléfonos argentinos a E.164 (sin +) para WhatsApp."""

from __future__ import annotations

import re


def digits_only(value: str | None) -> str:
    return re.sub(r"\D", "", str(value or ""))


def to_whatsapp_e164(phone: str | None) -> str | None:
    """
    Convierte un teléfono local a formato internacional sin '+'.
    Ejemplos:
      3515551234   → 5493515551234
      03515551234  → 5493515551234
      5493515551234 → 5493515551234
      +54 9 351 555-1234 → 5493515551234
    """
    digits = digits_only(phone)
    if not digits:
        return None

    if digits.startswith("00"):
        digits = digits[2:]

    if digits.startswith("0"):
        digits = digits[1:]

    if not digits.startswith("54"):
        digits = f"54{digits}"

    # Celulares AR: después del código de país va el 9.
    if digits.startswith("54") and not digits.startswith("549"):
        digits = f"549{digits[2:]}"

    # Mínimo razonable: 54 + 9 + área(2-4) + número ≈ 12–13 dígitos.
    if len(digits) < 12 or len(digits) > 15:
        return None
    return digits
