"""Carga de PON SN faltantes por usuario PPPoE. No realiza llamadas a la red."""
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict

from sqlalchemy.orm import load_only, selectinload

from ..extensions import db
from ..models.client import Client
from ..models.connection import Connection
from ..smartolt.service import normalize_sn

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 10000


class PreviewChanged(Exception):
    pass


def parse_csv(raw: bytes) -> list[dict]:
    if len(raw) > MAX_BYTES:
        raise ValueError("El CSV supera los 2 MB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("Guardá el archivo como CSV UTF-8 e intentá de nuevo.") from None
    source = io.StringIO(text, newline="")
    delimiter = ";" if ";" in source.readline() else ","
    source.seek(0)
    reader = csv.reader(source, delimiter=delimiter, strict=True)
    rows = []
    try:
        header = [v.strip().lower() for v in next(reader, [])]
        if sorted(header) != ["nombre", "ponsn", "userpppoe"]:
            raise ValueError("El encabezado debe tener las columnas nombre, ponsn y userpppoe.")
        for fields in reader:
            if not any(v.strip() for v in fields):
                continue
            if len(fields) != len(header):
                raise ValueError(f"Fila {reader.line_num}: se esperaban tres columnas.")
            if len(rows) >= MAX_ROWS:
                raise ValueError("Se admiten hasta 10.000 filas por archivo.")
            data = dict(zip(header, (v.strip() for v in fields)))
            rows.append({
                "line": reader.line_num,
                "name": data["nombre"],
                "username": data["userpppoe"],
                "sn": data["ponsn"],
            })
    except csv.Error as error:
        raise ValueError(f"CSV mal formado en la fila {reader.line_num}.") from error
    if not rows:
        raise ValueError("El CSV no contiene datos para importar.")
    return rows


def import_serials(raw: bytes, *, preview_id: str | None = None) -> dict:
    rows = parse_csv(raw)
    users = Counter(row["username"] for row in rows)
    serials = Counter(normalize_sn(row["sn"]) for row in rows)
    by_user = defaultdict(list)
    assigned = Counter()
    query = Connection.query.options(
        load_only(Connection.id, Connection.client_id, Connection.pppoe_username, Connection.pon_sn, Connection.status),
        selectinload(Connection.client).load_only(Client.full_name, Client.is_active),
    )
    if preview_id is not None:
        # No hay índice único de SN. Serializar las confirmaciones y volver a
        # comprobar todos los dueños (también los que no figuran en el CSV).
        query = query.order_by(Connection.id).populate_existing().with_for_update()
    for conn in query.all():
        by_user[conn.pppoe_name().strip()].append(conn)
        if conn.pon_sn:
            assigned[normalize_sn(conn.pon_sn)] += 1

    changes = []
    for row in rows:
        user = row["username"]
        sn = normalize_sn(row["sn"])
        matches = by_user[user]
        conn = matches[0] if len(matches) == 1 else None
        current = normalize_sn(conn.pon_sn) if conn else ""
        row.update(
            connection_id=conn.id if conn else None,
            client_id=conn.client_id if conn else None,
            client=conn.client.full_name if conn and conn.client else None,
            current_sn=conn.pon_sn if conn else None,
            status="review",
        )
        if not user:
            row["reason"] = "Falta usuario PPPoE"
        elif users[user] > 1:
            row["reason"] = "PPPoE repetido en el CSV"
        elif not re.fullmatch(r"[A-Za-z0-9 :\-]+", row["sn"]) or not re.fullmatch(r"[A-Z]{4}[0-9A-F]{8}", sn):
            row["reason"] = "SN inválido"
        elif serials[sn] > 1:
            row["reason"] = "SN repetido en el CSV"
        elif not matches:
            row["reason"] = "PPPoE no encontrado"
        elif conn is None:
            row["reason"] = "PPPoE en varias conexiones"
        elif not (conn.pppoe_username or "").strip():
            # pppoe_name usa el ID por defecto; no basta para identificar una ONU.
            row["reason"] = "Solo coincide el ID, sin usuario PPPoE cargado"
        elif assigned[sn] and (current != sn or assigned[sn] > 1):
            row["reason"] = "SN asignado a otra conexión"
        elif current == sn:
            row.update(status="same", reason="Ya coincide")
        elif (conn.pon_sn or "").strip():
            row["reason"] = "Ya tiene otro SN"
        elif not conn.client or not conn.client.is_active or conn.status == "DISABLED":
            row["reason"] = "Cliente o conexión inactiva"
        else:
            row.update(status="ready", reason="Para cargar", sn=sn)
            changes.append((conn, sn))

    # La confirmación se refiere al mismo archivo y a las mismas conexiones
    # que vio el administrador. Nunca aceptar IDs ni asignaciones del navegador.
    digest = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()
    if preview_id is None:
        return {"preview_id": digest, "rows": rows}
    if preview_id != digest:
        db.session.rollback()
        raise PreviewChanged
    for conn, sn in changes:
        # El setter del modelo invalida la referencia anterior de SmartOLT.
        conn.pon_sn = sn
    db.session.commit()
    return {"updated": len(changes)}
