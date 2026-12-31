"""Normalización de teléfonos argentinos y texto GSM-7 para SMS."""
from __future__ import annotations

import math
import re
import unicodedata

PHONE_PREFIXES = ("549", "54")

# Caracteres ASCII que entran en GSM-7 ocupando un lugar.
_GSM_SAFE = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 \n"
    "!\"#$%&'()*+,-./:;<=>?@_"
)
_REPLACEMENTS = {
    "“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "…": "...",
    "¿": "", "¡": "", "°": "", "º": "", "ª": "", "\t": " ", "\r": "",
    "[": "(", "]": ")", "{": "(", "}": ")", "|": "/", "\\": "/", "~": "-", "^": "", "`": "'",
    "\u00a0": " ",
}


def to_gsm(text: str) -> str:
    """Pasa el texto a caracteres GSM-7 (sin tildes) para que cada SMS rinda 160."""
    out = []
    for ch in text or "":
        ch = _REPLACEMENTS.get(ch, ch)
        for c in unicodedata.normalize("NFKD", ch):
            if c in _GSM_SAFE:
                out.append(c)
    cleaned = "".join(out)
    cleaned = re.sub(r"[ ]{2,}", " ", cleaned)
    return "\n".join(line.strip() for line in cleaned.split("\n")).strip()


def sms_parts(text: str) -> int:
    n = len(text)
    if n == 0:
        return 0
    return 1 if n <= 160 else math.ceil(n / 153)


def _national(digits: str) -> str | None:
    d = digits
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("549") and len(d) == 13:
        d = d[3:]
    elif d.startswith("54") and len(d) == 12:
        d = d[2:]
    if d.startswith("0"):
        d = d[1:]
    if len(d) == 11 and d.startswith("9"):
        d = d[1:]
    if len(d) == 12:
        options = {d[:i] + d[i + 2:] for i in (2, 3, 4) if d[i:i + 2] == "15"}
        if len(options) != 1:
            return None
        d = options.pop()
    if len(d) != 10 or d[0] not in "123":
        return None
    return d


def normalize_phone(raw: str | None, prefix: str = "549") -> str | None:
    """Devuelve el primer celular válido como dígitos con código de país, o None."""
    text = (raw or "").strip()
    if not text or re.search(r"[A-Za-z@]", text):
        return None

    whole = _national(re.sub(r"\D", "", text))
    if whole:
        return f"{prefix}{whole}"

    candidates: list[str] = []
    for chunk in re.split(r"[/,;|\n]|\s+-\s*|\s*-\s+", text):
        digits = re.sub(r"\D", "", chunk)
        if not digits:
            continue
        if _national(digits):
            candidates.append(digits)
            continue
        # Varios números de 10 dígitos pegados o separados por un guion.
        if len(digits) >= 20 and len(digits) % 10 == 0:
            candidates.extend(digits[i:i + 10] for i in range(0, len(digits), 10))

    for digits in candidates:
        national = _national(digits)
        if national:
            return f"{prefix}{national}"
    return None
