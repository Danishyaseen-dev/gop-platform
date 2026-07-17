"""
One backend serializer for quantities, so the API emits consistent numbers and
the frontend never has to clean them up.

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
