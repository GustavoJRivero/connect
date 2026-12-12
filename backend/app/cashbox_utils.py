"""Utilidades del módulo de caja: validación de comprobantes y compresión de imágenes."""
from __future__ import annotations

import io
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from flask import current_app

# Tope del archivo que aceptamos subir (ya comprimido por el navegador suele pesar < 500 KB).
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
# Protege contra "decompression bombs": una imagen chica en disco que ocupa GBs al abrirla.
MAX_PIXELS = 50_000_000
# Lado mayor tras comprimir. 1600 px alcanza para leer el texto de un ticket.
MAX_SIDE = 1600
WEBP_QUALITY = 72
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}

_INVOICE_RE = re.compile(r"^\s*(\d{1,5})\s*[-–]\s*(\d{1,8})\s*$")
_CUIT_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)


class ReceiptError(ValueError):
    """Error de validación del comprobante, con mensaje apto para el usuario."""


def normalize_cuit(value) -> Optional[str]:
    """Devuelve los 11 dígitos del CUIT/CUIL si es válido (dígito verificador incluido)."""
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) != 11:
        return None
    total = sum(int(d) * w for d, w in zip(digits[:10], _CUIT_WEIGHTS))
    check = 11 - (total % 11)
    if check == 11:
        check = 0
    elif check == 10:
        check = 9
    return digits if check == int(digits[10]) else None


def format_cuit(digits: Optional[str]) -> Optional[str]:
    if not digits or len(digits) != 11:
        return digits
    return f"{digits[:2]}-{digits[2:10]}-{digits[10]}"


def normalize_invoice_number(value) -> Optional[str]:
    """`1-1234` / `0001-00001234` → `00001-00001234` (punto de venta - número)."""
    m = _INVOICE_RE.match(str(value or ""))
    if not m:
        return None
    pos, num = int(m.group(1)), int(m.group(2))
    if pos == 0 or num == 0:
        return None
    return f"{pos:05d}-{num:08d}"


def uploads_dir() -> Path:
    base = current_app.config.get("UPLOADS_DIR") or "/app/data/uploads"
    return Path(base)


def compress_receipt(raw: bytes) -> bytes:
    """Valida que `raw` sea una imagen y la recomprime a WEBP (máx. 1600 px, sin EXIF).

    Siempre se reprocesa en el servidor: no se confía en lo que mande el navegador.
    """
    from PIL import Image, ImageOps, UnidentifiedImageError

    if not raw:
        raise ReceiptError("El archivo está vacío.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ReceiptError("La imagen es demasiado pesada (máximo 15 MB).")

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ALLOWED_FORMATS:
            raise ReceiptError("El comprobante tiene que ser una imagen JPG, PNG o WEBP.")
        if img.width * img.height > MAX_PIXELS:
            raise ReceiptError("La imagen tiene una resolución demasiado grande.")
        img.load()
    except ReceiptError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
        raise ReceiptError("El archivo no es una imagen válida (JPG, PNG o WEBP).")

    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    else:
        img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="WEBP", quality=WEBP_QUALITY, method=6)  # sin EXIF: no se copia metadata
    return out.getvalue()


def save_receipt(data: bytes) -> str:
    """Guarda la imagen ya comprimida y devuelve la ruta relativa a UPLOADS_DIR."""
    now = datetime.utcnow()
    rel = Path("receipts") / f"{now:%Y}" / f"{now:%m}" / f"{uuid.uuid4().hex}.webp"
    full = uploads_dir() / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    tmp = full.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, full)
    return rel.as_posix()


def resolve_receipt(rel_path: Optional[str]) -> Optional[Path]:
    """Ruta absoluta del comprobante, solo si queda dentro de UPLOADS_DIR."""
    if not rel_path:
        return None
    base = uploads_dir().resolve()
    full = (base / rel_path).resolve()
    if base not in full.parents or not full.is_file():
        return None
    return full


def delete_receipt(rel_path: Optional[str]) -> None:
    full = resolve_receipt(rel_path)
    if full is None:
        return
    try:
        full.unlink()
    except OSError:
        current_app.logger.warning("No se pudo borrar el comprobante %s", rel_path)
