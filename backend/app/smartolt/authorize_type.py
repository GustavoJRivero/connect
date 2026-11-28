"""Tipo de ONU que después usa autorizar, según el serial cargado en el pedido."""
from __future__ import annotations

from typing import Optional

from .service import detect_vendor, normalize_sn

AUTHORIZE_TYPE_DEFAULT = "GENERIC-GPON"
AUTHORIZE_TYPE_HUAWEI = "GENERIC-XGPON"


class OnuTypeError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def looks_huawei(raw_sn: Optional[str]) -> bool:
    sn = normalize_sn(raw_sn)
    if not sn:
        return False
    return detect_vendor(None, sn) == "HUAWEI"


def resolve_authorize_type(raw_sn: Optional[str], is_huawei, other_type: Optional[str]) -> Optional[str]:
    """Devuelve el onu_type a guardar, o None si no hay serial."""
    sn = normalize_sn(raw_sn)
    if not sn:
        return None
    if looks_huawei(sn):
        if is_huawei is True:
            return AUTHORIZE_TYPE_HUAWEI
        if is_huawei is False:
            text = (other_type or "").strip()
            if not text:
                raise OnuTypeError("Si no es Huawei, escribí qué ONU es.")
            return text[:120]
        raise OnuTypeError("El serial parece Huawei. Confirmá si es una ONU Huawei.")
    return AUTHORIZE_TYPE_DEFAULT


def flag_from_payload(data: dict, key: str):
    if key not in data or data.get(key) is None:
        return None
    value = data.get(key)
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "si", "sí", "yes"):
        return True
    if text in ("0", "false", "no"):
        return False
    return None
