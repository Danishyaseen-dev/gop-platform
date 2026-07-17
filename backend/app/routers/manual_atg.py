"""
Manual ATG for depots.

Depots have no automatic tank gauging, so stock is recorded by hand. The
lifecycle is: draft -> submitted -> verified. History is never overwritten — a
correction is a NEW reading linked to the original via `corrects_id`; verifying
that correction marks the original 'corrected'. Every action is audited.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import ManualReading, Site, Tank, User
from ..schemas import ManualCorrection, ManualReadingCreate
from ..security import can_write_site, current_user, require
from ..services.audit import record

router = APIRouter(prefix="/api", tags=["manual-atg"])


def _serialize(m: ManualReading) -> dict:
    return {
        "id": m.id,
        "site_id": m.site_id,
        "tank_id": m.tank_id,
        "product_id": m.product_id,
        "opening_stock_l": m.opening_stock_l,
        "received_l": m.received_l,
        "issued_l": m.issued_l,
        "current_stock_l": m.current_stock_l,
        "expected_stock_l": m.expected_stock_l,
        "variance_l": m.variance_l,
        "water_mm": m.water_mm,
        "temperature_c": m.temperature_c,
        "density": m.density,
        "reading_at": m.reading_at,
        "entered_by": m.entered_by,
        "verified_by": m.verified_by,
        "verified_at": m.verified_at,
        "status": m.status,
        "remarks": m.remarks,
        "corrects_id": m.corrects_id,
        "created_at": m.created_at,
    }


def _depot_or_404(db: Session, site_id: int) -> Site:
    site = db.get(Site, site_id)
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    if site.kind != "depot":
        raise HTTPException(status_code=422, detail="Manual ATG is only for depots")
    return site


def _guard(user: User, site_id: int) -> None:
    if not can_write_site(user, site_id):
        raise HTTPException(status_code=403, detail="You do not have write access to this depot")


@router.get("/depots/{site_id}/manual-readings")
def list_readings(
    site_id: int,
    tank_id: int | None = None,
    status: str | None = None,
    limit: int = Query(200, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    _depot_or_404(db, site_id)
    q = select(ManualReading).where(ManualReading.site_id == site_id)
    if tank_id:
        q = q.where(ManualReading.tank_id == tank_id)
    if status:
        q = q.where(ManualReading.status == status)
    q = q.order_by(ManualReading.reading_at.desc(), ManualReading.id.desc()).limit(limit)
    return [_serialize(m) for m in db.execute(q).scalars().all()]


@router.post("/depots/{site_id}/manual-readings", status_code=201)
def create_reading(
    site_id: int,
    body: ManualReadingCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require("manager")),
):
    _depot_or_404(db, site_id)
    _guard(user, site_id)

    tank = db.get(Tank, body.tank_id)
    if not tank or tank.site_id != site_id:
        raise HTTPException(status_code=404, detail="Tank not found at this depot")

    m = ManualReading(
        site_id=site_id,
        tank_id=body.tank_id,
        product_id=body.product_id or tank.product_id,
        opening_stock_l=body.opening_stock_l,
        received_l=body.received_l,
        issued_l=body.issued_l,
        current_stock_l=body.current_stock_l,
        water_mm=body.water_mm,
        temperature_c=body.temperature_c,
        density=body.density,
        reading_at=body.reading_at or datetime.now(timezone.utc),
        entered_by=user.email,
        status="submitted" if body.submit else "draft",
        remarks=body.remarks,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    record(db, user, "MANUAL_READING_CREATE", "manual_reading", m.id,
           {"tank_id": m.tank_id, "status": m.status, "current_stock_l": m.current_stock_l})
    return _serialize(m)


@router.get("/manual-readings/{reading_id}")
def get_reading(reading_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    m = db.get(ManualReading, reading_id)
    if not m:
        raise HTTPException(status_code=404, detail="Reading not found")
    return _serialize(m)


@router.post("/manual-readings/{reading_id}/submit")
def submit_reading(reading_id: int, db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    m = db.get(ManualReading, reading_id)
    if not m:
        raise HTTPException(status_code=404, detail="Reading not found")
    _guard(user, m.site_id)
    if m.status != "draft":
        raise HTTPException(status_code=409, detail=f"Only a draft can be submitted (this is '{m.status}')")
    m.status = "submitted"
    db.commit()
    record(db, user, "MANUAL_READING_SUBMIT", "manual_reading", m.id, {"tank_id": m.tank_id})
    return _serialize(m)


@router.post("/manual-readings/{reading_id}/verify")
def verify_reading(reading_id: int, db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    """
    Approve a submitted reading. If this reading is a correction (corrects_id set),
    the original it supersedes is flipped to 'corrected' in the same transaction.
    """
    m = db.get(ManualReading, reading_id)
    if not m:
        raise HTTPException(status_code=404, detail="Reading not found")
    _guard(user, m.site_id)
    if m.status != "submitted":
        raise HTTPException(status_code=409, detail=f"Only a submitted reading can be verified (this is '{m.status}')")

    m.status = "verified"
    m.verified_by = user.email
    m.verified_at = datetime.now(timezone.utc)

    superseded = None
    if m.corrects_id:
        original = db.get(ManualReading, m.corrects_id)
        if original and original.status != "corrected":
            original.status = "corrected"
            superseded = original.id

    db.commit()
    record(db, user, "MANUAL_READING_VERIFY", "manual_reading", m.id,
           {"tank_id": m.tank_id, "supersedes": superseded, "current_stock_l": m.current_stock_l})
    return _serialize(m)


@router.post("/manual-readings/{reading_id}/correct", status_code=201)
def correct_reading(
    reading_id: int,
    body: ManualCorrection,
    db: Session = Depends(get_db),
    user: User = Depends(require("manager")),
):
    """
    Propose a correction to an existing reading. Creates a NEW 'submitted' reading
    linked to the original — the original is left untouched until the correction is
    verified (approve step). Nothing is ever overwritten.
    """
    original = db.get(ManualReading, reading_id)
    if not original:
        raise HTTPException(status_code=404, detail="Reading not found")
    _guard(user, original.site_id)
    if original.status not in ("verified", "submitted"):
        raise HTTPException(status_code=409, detail=f"Cannot correct a reading in status '{original.status}'")

    m = ManualReading(
        site_id=original.site_id,
        tank_id=original.tank_id,
        product_id=original.product_id,
        opening_stock_l=body.opening_stock_l,
        received_l=body.received_l,
        issued_l=body.issued_l,
        current_stock_l=body.current_stock_l,
        water_mm=body.water_mm,
        temperature_c=body.temperature_c,
        density=body.density,
        reading_at=body.reading_at or datetime.now(timezone.utc),
        entered_by=user.email,
        status="submitted",
        remarks=body.remarks,
        corrects_id=original.id,
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    record(db, user, "MANUAL_READING_CORRECT", "manual_reading", m.id,
           {"corrects_id": original.id, "tank_id": m.tank_id})
    return _serialize(m)


@router.get("/depots/{site_id}/reconciliation")
def reconciliation(site_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    """
    Per-tank book-vs-physical reconciliation from the latest VERIFIED reading:
    expected = opening + received − issued, variance = entered current − expected.
    """
    _depot_or_404(db, site_id)
    tanks = db.execute(
        select(Tank).where(Tank.site_id == site_id, Tank.is_active.is_(True))
    ).scalars().all()

    rows = db.execute(
        select(ManualReading)
        .where(ManualReading.site_id == site_id, ManualReading.status == "verified")
        .order_by(ManualReading.tank_id, ManualReading.reading_at.desc())
    ).scalars().all()
    latest: dict[int, ManualReading] = {}
    for m in rows:
        latest.setdefault(m.tank_id, m)

    out = []
    for t in tanks:
        m = latest.get(t.id)
        out.append({
            "tank_id": t.id,
            "tank": t.name,
            "capacity": t.capacity,
            "has_reading": m is not None,
            "reading_at": m.reading_at if m else None,
            "opening_stock_l": m.opening_stock_l if m else None,
            "received_l": m.received_l if m else None,
            "issued_l": m.issued_l if m else None,
            "current_stock_l": m.current_stock_l if m else None,
            "expected_stock_l": m.expected_stock_l if m else None,
            "variance_l": m.variance_l if m else None,
        })
    return out
