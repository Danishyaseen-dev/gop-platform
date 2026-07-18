"""
One backend serializer for quantities, so the API emits consistent numbers and
the frontend never has to clean them up.

UNITS: the database and the API are LITRES end to end — `litres()` normalises
API payload values and must stay litres. The DISPLAY unit is KL (1 KL =
1,000 L): conversion happens in the presentation layer (frontend/format.js).
`kl()` exists for any server-rendered display string (reports/exports) and
must never be used for API payload values.

- Fuel quantities are Litres, rounded to whole litres.
- Percentages (levels, utilisation) are rounded to 1 dp.

Kept deliberately tiny and dependency-free.
"""
from __future__ import annotations


def litres(n) -> float:
    """Normalise a litre quantity to a whole number."""
    try:
        return float(round(float(n or 0)))
    except (TypeError, ValueError):
        return 0.0


def pct(n, digits: int = 1) -> float:
    """Normalise a percentage to `digits` decimal places (default 1)."""
    try:
        return round(float(n or 0), digits)
    except (TypeError, ValueError):
        return 0.0


def kl(n_litres) -> str:
    """DISPLAY ONLY: format a litre quantity as KL, e.g. 18450 -> '18.45 KL'."""
    try:
        v = float(n_litres or 0) / 1000.0
    except (TypeError, ValueError):
        v = 0.0
    s = f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{s or '0'} KL"
