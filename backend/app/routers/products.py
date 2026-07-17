from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Product, Tank, Transaction, User
from ..schemas import ProductCreate, ProductOut, ProductUpdate
from ..security import current_user, require
from ..services.audit import record

router = APIRouter(prefix="/api/products", tags=["products"])


@router.get("", response_model=list[ProductOut])
def list_products(active_only: bool = False, db: Session = Depends(get_db), _: User = Depends(current_user)):
    q = db.query(Product)
    if active_only:
        q = q.filter(Product.is_active.is_(True))
    return q.order_by(Product.name).all()


@router.post("", response_model=ProductOut, status_code=201)
def create_product(body: ProductCreate, db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    code = body.code.strip().upper()
    if db.query(Product).filter(Product.code == code).first():
        raise HTTPException(status_code=409, detail=f"Product code '{code}' is already in use")
    p = Product(**{**body.model_dump(), "code": code})
    db.add(p)
    db.commit()
    db.refresh(p)
    record(db, user, "PRODUCT_CREATE", "product", p.id, {"name": p.name, "code": p.code})
    return p


@router.patch("/{product_id}", response_model=ProductOut)
def update_product(product_id: int, body: ProductUpdate,
                   db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")

    before = {"name": p.name, "code": p.code, "price": p.price_per_unit, "active": p.is_active}
    patch = body.model_dump(exclude_unset=True)
    if "code" in patch and patch["code"]:
        patch["code"] = patch["code"].strip().upper()
        clash = db.query(Product).filter(Product.code == patch["code"], Product.id != product_id).first()
        if clash:
            raise HTTPException(status_code=409, detail=f"Product code '{patch['code']}' is already in use")
    for k, v in patch.items():
        setattr(p, k, v)

    db.commit()
    db.refresh(p)
    record(db, user, "PRODUCT_UPDATE", "product", p.id, {"before": before, "after": patch})
    return p


@router.get("/{product_id}/deletable")
def deletable(product_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    """Why a product can or cannot be deleted — drives the UI before it tries."""
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")
    tanks = db.query(Tank).filter(Tank.product_id == product_id).count()
    txs = db.query(Transaction).filter(Transaction.product_id == product_id).count()
    if txs:
        return {"ok": False, "reason": f"{txs} transaction(s) reference this product"}
    if tanks:
        return {"ok": False, "reason": f"still assigned to {tanks} tank(s)"}
    return {"ok": True, "reason": ""}


@router.delete("/{product_id}", status_code=204)
def delete_product(product_id: int, db: Session = Depends(get_db), user: User = Depends(require("manager"))):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")

    if db.query(Transaction).filter(Transaction.product_id == product_id).count():
        raise HTTPException(status_code=409, detail="Cannot delete: transaction history exists. Disable it instead.")
    if db.query(Tank).filter(Tank.product_id == product_id).count():
        raise HTTPException(status_code=409, detail="Cannot delete: still assigned to one or more tanks.")

    name = p.name
    p.soft_delete()          # soft delete — recoverable, hidden by the default filter
    db.commit()
    record(db, user, "PRODUCT_DELETE", "product", product_id, {"name": name, "soft": True})
