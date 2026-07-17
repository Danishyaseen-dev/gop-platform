from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import Tank, TankReading, User
from ..schemas import IngestBatch
from ..security import require, current_user
from ..services.atg import derive, latest_readings

router = APIRouter(prefix="/api/atg", tags=["atg"])


@router.get("/status")
def status(db: Session = Depends(get_db), _: User = Depends(current_user)):
    """Tells the UI whether it is looking at real gauge data or the simulator."""
    latest = db.query(TankReading).order_by(TankReading.recorded_at.desc()).first()
    return {
        "simulator_enabled": settings.ATG_SIMULATOR,
        "mode": "SIMULATED" if settings.ATG_SIMULATOR else "LIVE",
        "last_sync": latest.recorded_at if latest else None,
        "last_source": latest.source if latest else None,
    }


@router.post("/ingest")
def ingest(batch: IngestBatch, db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    """
    REAL GAUGE FEED lands here.

    Point your ATG / SCADA controller at this endpoint and the whole platform
    switches to live data — no other change is needed. Set ATG_SIMULATOR=false
    in production so simulated rows stop being written.
    """
    if not batch.readings:
        raise HTTPException(status_code=422, detail="No readings supplied")

    ids = {r.tank_id for r in batch.readings}
    known = {t.id for t in db.query(Tank.id).filter(Tank.id.in_(ids)).all()}
    unknown = ids - {k for k in known} if known else ids
    # db.query(Tank.id) returns rows; normalise
    known = {row[0] for row in db.query(Tank.id).filter(Tank.id.in_(ids)).all()}
    unknown = ids - known
    if unknown:
        raise HTTPException(status_code=404, detail=f"Unknown tank_id(s): {sorted(unknown)}")

    now = datetime.now(timezone.utc)
    rows = [
        TankReading(
            tank_id=r.tank_id, volume=r.volume, water_mm=r.water_mm,
            temperature_c=r.temperature_c, density=r.density,
            source="atg", recorded_at=r.recorded_at or now,
        )
        for r in batch.readings
    ]
    db.add_all(rows)
    db.commit()
    return {"ok": True, "ingested": len(rows)}


@router.get("/tanks/{tank_id}/history")
def history(tank_id: int, limit: int = 100, db: Session = Depends(get_db), _: User = Depends(current_user)):
    limit = max(1, min(limit, 500))
    rows = (db.query(TankReading)
              .filter(TankReading.tank_id == tank_id)
              .order_by(TankReading.recorded_at.desc())
              .limit(limit).all())
    return [
        {"volume": r.volume, "water_mm": r.water_mm, "temperature_c": r.temperature_c,
         "density": r.density, "source": r.source, "recorded_at": r.recorded_at}
        for r in reversed(rows)
    ]
