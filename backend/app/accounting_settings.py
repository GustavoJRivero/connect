"""Parámetros de Contabilidad editables: alícuotas de IVA disponibles e Ingresos Brutos (IIBB).

Se guardan en la tabla `settings` (clave/valor) para no requerir migraciones al cambiarlos.
Un cambio de alícuota aplica a todos los meses (no se guarda historial de alícuotas).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from .extensions import db
from .models.setting import Setting

IVA_RATES_KEY = "accounting.iva_rates"
IIBB_ENABLED_KEY = "accounting.iibb_enabled"
IIBB_RATE_KEY = "accounting.iibb_rate"
IIBB_SURCHARGE_KEY = "accounting.iibb_surcharge"

DEFAULT_IVA_RATES = ["0", "2.5", "5", "10.5", "21", "27"]
DEFAULT_IIBB_RATE = Decimal("2.9")  # Chaco
DEFAULT_IIBB_SURCHARGE = Decimal("10")  # adicional sobre el impuesto determinado
MAX_IVA_RATES = 12


def _get(key: str) -> str:
    row = db.session.get(Setting, key)
    return ((row.value if row else None) or "").strip()


def _set(key: str, value: str) -> None:
    row = db.session.get(Setting, key)
    if row:
        row.value = value
    else:
        db.session.add(Setting(key=key, value=value))


def parse_percent(raw, *, max_value: Decimal = Decimal("100")) -> Decimal | None:
    """'2,9' / '2.9' → Decimal(2.90). None si no es un porcentaje válido (0 a `max_value`)."""
    try:
        d = Decimal(str(raw).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None
    if not d.is_finite() or d < 0 or d > max_value:
        return None
    return d.quantize(Decimal("0.01"))


def fmt_pct(d: Decimal) -> str:
    """Decimal → texto sin ceros de más ni notación científica ('21', '10.5', '10', '0')."""
    d = Decimal(d)
    return "0" if d == 0 else format(d.normalize(), "f")


def _norm_rate(d: Decimal) -> str:
    return fmt_pct(d)


def iva_rates() -> list[str]:
    """Alícuotas de IVA habilitadas (texto canónico), ordenadas."""
    raw = _get(IVA_RATES_KEY)
    rates: list[Decimal] = []
    for part in raw.split(","):
        d = parse_percent(part)
        if d is not None and d not in rates:
            rates.append(d)
    if not rates:
        rates = [Decimal(r) for r in DEFAULT_IVA_RATES]
    return [_norm_rate(d) for d in sorted(rates)]


def iva_rate_set() -> set[Decimal]:
    return {Decimal(r).quantize(Decimal("0.01")) for r in iva_rates()}


def iibb_config() -> dict:
    rate = parse_percent(_get(IIBB_RATE_KEY), max_value=Decimal("100")) if _get(IIBB_RATE_KEY) else None
    sur = parse_percent(_get(IIBB_SURCHARGE_KEY), max_value=Decimal("1000")) if _get(IIBB_SURCHARGE_KEY) else None
    enabled_raw = _get(IIBB_ENABLED_KEY)
    return {
        "enabled": enabled_raw != "0",
        "rate": rate if rate is not None else DEFAULT_IIBB_RATE,
        "surcharge": sur if sur is not None else DEFAULT_IIBB_SURCHARGE,
    }


def save_config(*, rates: list[Decimal], iibb_enabled: bool, iibb_rate: Decimal, iibb_surcharge: Decimal) -> None:
    unique = sorted({r.quantize(Decimal("0.01")) for r in rates})
    _set(IVA_RATES_KEY, ",".join(_norm_rate(r) for r in unique))
    _set(IIBB_ENABLED_KEY, "1" if iibb_enabled else "0")
    _set(IIBB_RATE_KEY, str(iibb_rate))
    _set(IIBB_SURCHARGE_KEY, str(iibb_surcharge))
    db.session.commit()
