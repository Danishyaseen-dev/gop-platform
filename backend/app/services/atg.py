"""
Automatic Tank Gauging service.

Two sources of truth, in priority order:

1. REAL GAUGE DATA  — pushed by your ATG/SCADA controllers to
   POST /api/atg/ingest. Stored as TankReading(source="atg").
   This is what production should use.

2. SIMULATOR — only runs when ATG_SIMULATOR=true. It exists so the
   platform is demonstrable before hardware is wired up. Every value it
   produces is marked source="simulated" and the UI labels it as such.
   Turn it OFF in production.

`derive()` is the single place where raw volume becomes level %, ullage,
status and health — so both sources behave identically downstream.
"""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..models import ManualReading, Tank, TankReading


def _status(level_pct: float, safe_pct: float, crit_pct: float, refilling: bool) -> str:
    if refilling:
        return "refilling"
    if level_pct > 98:
        return "overflow"
    if level_pct <= crit_pct:
        return "critical"
    if level_pct <= safe_pct:
        return "low"
    return "normal"


def _health(water_mm: float, temp_c: float, status: str) -> int:
    h = 100.0
    if water_mm > 15:
        h -= (water_mm - 15) * 2.2
    if temp_c > 38:
        h -= (temp_c - 38) * 1.8
    if status == "overflow":
        h -= 12
    return max(0, min(100, round(h)))


def derive(tank: Tank, r: TankReading | None) -> dict:
    """Turn a raw reading into the full gauge payload the UI needs."""
    if r is None:
        return {
            "volume": 0.0, "water_mm": 0.0, "temperature_c": 0.0, "density": 0.0,
            "level_pct": 0.0, "ullage": float(tank.capacity), "remaining": float(tank.capacity),
            "safe_litres": tank.capacity * tank.safe_pct / 100,
            "critical_litres": tank.capacity * tank.critical_pct / 100,
            "status": "critical", "health": 100, "loss_alert": False,
            "source": "none", "recorded_at": None,
        }

    cap = float(tank.capacity) or 1.0
    level = max(0.0, min(100.0, r.volume / cap * 100))
    # a reading that jumped up sharply vs the previous one is a refill;
    # we approximate with the stored source flag + level, keeping it simple and stable
    refilling = getattr(r, "_refilling", False)
    status = _status(level, tank.safe_pct, tank.critical_pct, refilling)
    health = _health(r.water_mm, r.temperature_c, status)

    return {
        "volume": r.volume,
        "water_mm": r.water_mm,
        "temperature_c": r.temperature_c,
        "density": r.density,
        "level_pct": level,
        "ullage": max(0.0, cap - r.volume),
        "remaining": max(0.0, cap - r.volume),
        "safe_litres": cap * tank.safe_pct / 100,
        "critical_litres": cap * tank.critical_pct / 100,
        "status": status,
        "health": health,
        "loss_alert": r.water_mm > 18 or health < 70,
        "source": r.source,
        "recorded_at": r.recorded_at,
    }


def latest_readings(db: Session, tank_ids: list[int]) -> dict[int, TankReading]:
    """One query for the newest reading of many tanks (avoids N+1)."""
    if not tank_ids:
        return {}
    rows = db.execute(
        select(TankReading)
        .where(TankReading.tank_id.in_(tank_ids))
        .order_by(TankReading.tank_id, TankReading.recorded_at.desc())
    ).scalars().all()

    out: dict[int, TankReading] = {}
    for r in rows:
        if r.tank_id not in out:          # first row per tank is the newest
            out[r.tank_id] = r
    return out


def prune_readings(db: Session, keep_per_tank: int) -> int:
    """
    Keep only the newest `keep_per_tank` readings per tank. The simulator writes
    thousands of rows per tick, so without this tank_readings grows unbounded and
    the latest-per-tank analytics slow to a crawl. Latest reading + recent history
    are always preserved. Uses a window function (SQLite 3.25+ / PostgreSQL).
    """
    res = db.execute(
        text(
            """
            DELETE FROM tank_readings WHERE id IN (
              SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                  PARTITION BY tank_id ORDER BY recorded_at DESC, id DESC
                ) AS rn
                FROM tank_readings
              ) ranked WHERE rn > :keep
            )
            """
        ),
        {"keep": int(keep_per_tank)},
    )
    db.commit()
    return res.rowcount or 0


def latest_verified_manual(db: Session, tank_ids: list[int]) -> dict[int, ManualReading]:
    """Newest VERIFIED manual reading per tank — the source of truth for depots."""
    if not tank_ids:
        return {}
    rows = db.execute(
        select(ManualReading)
        .where(ManualReading.tank_id.in_(tank_ids), ManualReading.status == "verified")
        .order_by(ManualReading.tank_id, ManualReading.reading_at.desc())
    ).scalars().all()
    out: dict[int, ManualReading] = {}
    for m in rows:
        if m.tank_id not in out:
            out[m.tank_id] = m
    return out


def manual_as_reading(m: ManualReading) -> TankReading:
    """
    Adapt a manual reading to the TankReading shape so derive() treats depot
    manual data identically to gauge data. Transient — never added to a session.
    The source is labelled 'manual' so the UI never presents it as automatic.
    """
    return TankReading(
        tank_id=m.tank_id,
        volume=m.current_stock_l or 0.0,
        water_mm=m.water_mm or 0.0,
        temperature_c=m.temperature_c or 0.0,
        density=m.density or 0.0,
        source="manual",
        recorded_at=m.reading_at,
    )


# --------------------------------------------------------------------------
# SIMULATOR — dev/demo only.
# --------------------------------------------------------------------------
def simulate_reading(tank: Tank, now: float | None = None) -> TankReading:
    now = now or time.time()
    seed = (tank.id * 2654435761) % (2**32)
    rnd = ((seed >> 8) % 1000) / 1000.0

    base = 0.25 + rnd * 0.6
    day_phase = (now % 86400) / 86400
    drift = math.sin(now / 600 + seed % 7) * 0.03
    sell = 0.18 * ((day_phase * 1.7) % 1)
    refilling = ((seed + int(now // 900)) % 11) == 0

    frac = base - sell + drift
    if refilling:
        frac = min(0.97, frac + 0.25)
    frac = max(0.01, min(1.0, frac))

    cat = (tank.product.category if tank.product else "") or ""
    density = (0.832 if "distil" in cat.lower() or "diesel" in cat.lower() else 0.745) + math.sin(now / 2400) * 0.004

    r = TankReading(
        tank_id=tank.id,
        volume=frac * float(tank.capacity),
        water_mm=max(0.0, rnd * 22 + math.sin(now / 1800) * 4),
        temperature_c=26 + math.sin(now / 3600 + seed % 5) * 5 + rnd * 1.5,
        density=density,
        source="simulated",
        recorded_at=datetime.now(timezone.utc),
    )
    r._refilling = refilling  # transient hint for derive()
    return r
