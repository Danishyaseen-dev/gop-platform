from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Product, Site, Tank, TankAssignment, Transaction, User
from ..schemas import AssignmentOut, Reassign, TankCreate, TankUpdate
from ..security import can_write_site, current_user, require
from ..services.atg import derive, latest_readings
from ..services.audit import record

router = APIRouter(prefix="/api", tags=["tanks"])

# a tank is "empty" below this fraction of capacity (heel/residual tolerance)
EMPTY_TOLERANCE = 0.005


def _guard_site(user: User, site_id: int):
    if not can_write_site(user, site_id):
        raise HTTPException(status_code=403, detail="You do not have write access to this site")


@router.post("/sites/{site_id}/tanks", status_code=201)
def create_tank(site_id: int, body: TankCreate,
                db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    site = db.get(Site, site_id)
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")
    _guard_site(user, site_id)

    if db.query(Tank).filter(Tank.site_id == site_id, Tank.tank_no == body.tank_no).first():
        raise HTTPException(status_code=409, detail=f"Tank #{body.tank_no} already exists at this site")
    if body.product_id and not db.get(Product, body.product_id):
        raise HTTPException(status_code=404, detail="Product not found")
    if body.critical_pct >= body.safe_pct:
        raise HTTPException(status_code=422, detail="Critical % must be lower than safe %")

    t = Tank(site_id=site_id, **body.model_dump())
    db.add(t)
    db.commit()
    db.refresh(t)
    record(db, user, "TANK_CREATE", "tank", t.id, {"site": site.name, "tank": t.name, "capacity": t.capacity})
    return {"id": t.id, "name": t.name, "tank_no": t.tank_no, "capacity": t.capacity}


@router.patch("/tanks/{tank_id}")
def update_tank(tank_id: int, body: TankUpdate,
                db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    t = db.get(Tank, tank_id)
    if not t:
        raise HTTPException(status_code=404, detail="Tank not found")
    _guard_site(user, t.site_id)

    patch = body.model_dump(exclude_unset=True)
    safe = patch.get("safe_pct", t.safe_pct)
    crit = patch.get("critical_pct", t.critical_pct)
    if crit >= safe:
        raise HTTPException(status_code=422, detail="Critical % must be lower than safe %")

    for k, v in patch.items():
        setattr(t, k, v)
    db.commit()
    record(db, user, "TANK_UPDATE", "tank", t.id, patch)
    return {"ok": True}


@router.get("/tanks/{tank_id}/assignments", response_model=list[AssignmentOut])
def assignment_history(tank_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    return (db.query(TankAssignment)
              .filter(TankAssignment.tank_id == tank_id)
              .order_by(TankAssignment.changed_at.desc()).all())


@router.post("/tanks/{tank_id}/reassign")
def reassign(tank_id: int, body: Reassign,
             db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    """
    Change the fuel product held in a tank.

    Policy: the tank must be EMPTY. Mixing products is a contamination risk, so a
    non-empty tank is refused (409) unless an ADMIN explicitly overrides. The
    residual volume and the override flag are written to history + the audit log.
    """
    t = db.get(Tank, tank_id)
    if not t:
        raise HTTPException(status_code=404, detail="Tank not found")
    _guard_site(user, t.site_id)

    new_product = db.get(Product, body.product_id)
    if not new_product:
        raise HTTPException(status_code=404, detail="Product not found")
    if not new_product.is_active:
        raise HTTPException(status_code=422, detail="Cannot assign a disabled product")
    if t.product_id == body.product_id:
        raise HTTPException(status_code=422, detail="Tank already holds this product")

    reading = latest_readings(db, [t.id]).get(t.id)
    d = derive(t, reading)
    residual = d["volume"]
    is_empty = residual <= t.capacity * EMPTY_TOLERANCE

    if not is_empty:
        if not body.admin_override:
            raise HTTPException(
                status_code=409,
                detail=f"Tank holds {residual:,.0f} L. It must be empty before reassignment. "
                       f"An administrator may override.",
            )
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Only an administrator may override the empty-tank rule")

    old_product_id = t.product_id
    t.product_id = body.product_id

    db.add(TankAssignment(
        tank_id=t.id,
        from_product_id=old_product_id,
        to_product_id=body.product_id,
        residual_litres=residual,
        admin_override=bool(body.admin_override and not is_empty),
        changed_by=user.email,
    ))
    db.add(Transaction(
        site_id=t.site_id, tank_id=t.id, product_id=body.product_id,
        tx_type="TRANSFER", litres=0,
        note=f"Product reassignment{' (ADMIN OVERRIDE)' if not is_empty else ''}",
        created_by=user.email,
    ))
    db.commit()

    old = db.get(Product, old_product_id) if old_product_id else None
    record(db, user, "TANK_REASSIGN", "tank", t.id, {
        "site_id": t.site_id, "tank": t.name,
        "from": old.name if old else None, "to": new_product.name,
        "residual_litres": round(residual), "admin_override": not is_empty,
    })
    return {"ok": True, "residual_litres": residual, "admin_override": not is_empty}


@router.delete("/tanks/{tank_id}", status_code=204)
def delete_tank(tank_id: int, db: Session = Depends(get_db), user: User = Depends(require("admin"))):
    t = db.get(Tank, tank_id)
    if not t:
        raise HTTPException(status_code=404, detail="Tank not found")
    if db.query(Transaction).filter(Transaction.tank_id == tank_id).count():
        raise HTTPException(status_code=409, detail="Cannot delete a tank with transaction history. Deactivate it instead.")
    name = t.name
    t.soft_delete()          # soft delete — recoverable, hidden by the default filter
    db.commit()
    record(db, user, "TANK_DELETE", "tank", tank_id, {"name": name, "soft": True})
