from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuditLog, Product, Site, Tank, Transaction, User
from ..schemas import AuditOut, TxCreate, TxOut
from ..security import can_write_site, current_user, require
from ..services.audit import record

router = APIRouter(prefix="/api", tags=["inventory"])

TX_TYPES = ("RECEIPT", "SALE", "REFILL", "TRANSFER", "LOSS", "ADJUSTMENT")


@router.get("/sites/{site_id}/transactions", response_model=list[TxOut])
def list_tx(site_id: int, limit: int = Query(100, le=500),
            db: Session = Depends(get_db), _: User = Depends(current_user)):
    return (db.query(Transaction)
              .filter(Transaction.site_id == site_id)
              .order_by(Transaction.created_at.desc())
              .limit(limit).all())


@router.post("/sites/{site_id}/transactions", response_model=TxOut, status_code=201)
def create_tx(site_id: int, body: TxCreate,
              db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    if not db.get(Site, site_id):
        raise HTTPException(status_code=404, detail="Site not found")
    if not can_write_site(user, site_id):
        raise HTTPException(status_code=403, detail="You do not have write access to this site")
    if body.tx_type not in TX_TYPES:
        raise HTTPException(status_code=422, detail=f"tx_type must be one of {TX_TYPES}")
    if body.litres <= 0:
        raise HTTPException(status_code=422, detail="Litres must be greater than zero")

    product_id = body.product_id
    if body.tank_id:
        t = db.get(Tank, body.tank_id)
        if not t or t.site_id != site_id:
            raise HTTPException(status_code=404, detail="Tank not found at this site")
        product_id = product_id or t.product_id

    tx = Transaction(
        site_id=site_id, tank_id=body.tank_id, product_id=product_id,
        tx_type=body.tx_type, litres=body.litres, unit_price=body.unit_price,
        note=body.note, created_by=user.email,
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    record(db, user, f"TX_{body.tx_type}", "transaction", tx.id,
           {"site_id": site_id, "litres": body.litres, "tank_id": body.tank_id})
    return tx


@router.get("/audit", response_model=list[AuditOut])
def audit(limit: int = Query(200, le=500), db: Session = Depends(get_db), _: User = Depends(require("manager"))):
    return db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit).all()
