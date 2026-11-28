"""Lectura tolerante de las respuestas de SmartOLT para el trabajo de campo.

La API cambia los nombres de los campos según el endpoint. Estas funciones
buscan tarjeta, puerto y OLT sin asumir una forma fija.
"""
from __future__ import annotations

from typing import Any, Optional

_BOARD_KEYS = ("board", "slot", "card", "board_id", "slot_id")
_PORT_KEYS = ("port", "pon_port", "pon", "port_id", "pon_id")
_OLT_KEYS = ("olt_id", "olt_name", "olt_unique_id", "oltid")
_ONU_KEYS = ("onu", "onu_id", "onu_number", "onu_num", "onu_index")


def first_value(record: dict, *keys: str) -> Any:
    for key in keys:
        if key in record and record[key] is not None and str(record[key]).strip() != "":
            return record[key]
    return None


def coerce_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _looks_like_location(record: dict) -> bool:
    return coerce_int(first_value(record, *_BOARD_KEYS)) is not None and coerce_int(
        first_value(record, *_PORT_KEYS)
    ) is not None


def unwrap_record(data: Any) -> dict:
    if isinstance(data, dict):
        if _looks_like_location(data):
            return data
        for key in ("response", "data", "onu", "onu_details", "result", "details", "onus"):
            nested = data.get(key)
            if nested is not None:
                found = unwrap_record(nested)
                if found:
                    return found
        for val in data.values():
            if isinstance(val, list) and val and isinstance(val[0], dict):
                found = unwrap_record(val[0])
                if found:
                    return found
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                found = unwrap_record(item)
                if found:
                    return found
    return {}


def parse_location(data: Any) -> Optional[dict]:
    """Tarjeta, puerto y, si vienen, OLT y número de ONU."""
    record = unwrap_record(data)
    if not record:
        return None
    board = coerce_int(first_value(record, *_BOARD_KEYS))
    port = coerce_int(first_value(record, *_PORT_KEYS))
    if board is None or port is None:
        return None
    olt = first_value(record, *_OLT_KEYS)
    onu = first_value(record, *_ONU_KEYS)
    olt_text = str(olt).strip() if olt is not None else ""
    return {
        "board": board,
        "port": port,
        "olt": olt_text if olt_text and olt_text != "0" else "",
        "onu": str(onu).strip() if onu is not None else "",
        "sn": str(record.get("sn") or "").strip(),
    }


def extract_unconfigured(data: Any) -> list[dict]:
    found: list[dict] = []
    seen: set[tuple] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        loc = parse_location(node) if _looks_like_location(node) else None
        if loc is not None:
            key = (loc["sn"].upper(), loc["board"], loc["port"])
            if key not in seen:
                seen.add(key)
                found.append(node)
        for val in node.values():
            if isinstance(val, (list, dict)):
                walk(val)

    walk(data)
    return found
