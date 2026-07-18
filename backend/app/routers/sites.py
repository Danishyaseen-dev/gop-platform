from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..database import get_db
from ..models import Product, Site, Tank, Transaction, User
from ..schemas import SiteCreate, SiteOut, TankOut
from ..security import current_user, require
from ..services.atg import derive, latest_readings, latest_verified_manual, manual_as_reading
from ..services.audit import record
from ..services.format import litres as fmt_l, pct as fmt_pct

router = APIRouter(prefix="/api/sites", tags=["sites"])


@router.get("/map")
def map_points(
    kind: str | None = None,
    region: str | None = None,
    product_id: int | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(current_user),
):
    """
    Lightweight payload for the map — thousands of points must stay fast, so this
    returns only what a marker needs (no tanks, no readings).
    """
    q = select(Site.id, Site.kind, Site.name, Site.ro_type, Site.region,
               Site.zone, Site.lat, Site.lon, Site.depot_id, Site.image_path,
               Site.coords_flagged).where(Site.is_active.is_(True))
    if kind:
        q = q.where(Site.kind == kind)
    if region:
        q = q.where(Site.region == region)
    if product_id:
        sub = select(Tank.site_id).where(Tank.product_id == product_id).distinct()
        q = q.where(Site.id.in_(sub))

    rows = db.execute(q).all()
    return [
        {"id": r.id, "kind": r.kind, "name": r.name, "roType": r.ro_type,
         "region": r.region, "zone": r.zone, "lat": r.lat, "lon": r.lon, "depotId": r.depot_id,
         "image": f"/uploads/{r.image_path}" if r.image_path else None,
         "coordsFlagged": bool(r.coords_flagged)}
        for r in rows
    ]


@router.get("/filters")
def filters(db: Session = Depends(get_db), _: User = Depends(current_user)):
    regions = [r[0] for r in db.execute(
        select(Site.region).where(Site.region.is_not(None)).distinct().order_by(Site.region)).all()]
    zones = [r[0] for r in db.execute(
        select(Site.zone).where(Site.zone.is_not(None)).distinct().order_by(Site.zone)).all()]
    return {"regions": regions, "zones": zones}


@router.get("/{site_id}", response_model=SiteOut)
def get_site(site_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    s = db.get(Site, site_id)
    if not s:
        raise HTTPException(status_code=404, detail="Site not found")
    return s


@router.get("/{site_id}/dashboard")
def dashboard(site_id: int, db: Session = Depends(get_db), _: User = Depends(current_user)):
    """Everything the site drawer needs, in ONE round trip."""
    site = db.query(Site).options(selectinload(Site.tanks).selectinload(Tank.product)).get(site_id)
    if not site:
        raise HTTPException(status_code=404, detail="Site not found")

    tanks = [t for t in site.tanks if t.is_active]
    tank_ids = [t.id for t in tanks]
    reads = latest_readings(db, tank_ids)

    # Depots have no automatic gauging: overlay the latest VERIFIED manual reading
    # (labelled source="manual"). Falls back to the simulator until one exists.
    if site.kind == "depot":
        for tid, m in latest_verified_manual(db, tank_ids).items():
            reads[tid] = manual_as_reading(m)

    tank_payload, by_product = [], {}
    total_cap = total_stock = 0.0
    alerts = 0

    for t in tanks:
        d = derive(t, reads.get(t.id))
        total_cap += t.capacity
        total_stock += d["volume"]
        if d["status"] in ("low", "critical"):
            alerts += 1

        tank_payload.append({
            "id": t.id, "tank_no": t.tank_no, "name": t.name, "capacity": t.capacity,
            "safe_pct": t.safe_pct, "critical_pct": t.critical_pct,
            "product": None if not t.product else {
                "id": t.product.id, "name": t.product.name, "code": t.product.code,
                "color": t.product.color, "price_per_unit": t.product.price_per_unit,
            },
            "reading": d,
        })

        if t.product:
            b = by_product.setdefault(t.product.id, {
                "id": t.product.id, "name": t.product.name, "color": t.product.color,
                "code": t.product.code, "tanks": 0, "capacity": 0.0, "stock": 0.0,
            })
            b["tanks"] += 1
            b["capacity"] += t.capacity
            b["stock"] += d["volume"]

    depot = db.get(Site, site.depot_id) if site.depot_id else None
    connected = (db.query(func.count(Site.id)).filter(Site.depot_id == site.id).scalar()
                 if site.kind == "depot" else 0)

    # today's movements
    since = func.now()
    sales = db.query(func.coalesce(func.sum(Transaction.litres), 0.0)).filter(
        Transaction.site_id == site_id, Transaction.tx_type == "SALE").scalar() or 0.0
    receipts = db.query(func.coalesce(func.sum(Transaction.litres), 0.0)).filter(
        Transaction.site_id == site_id, Transaction.tx_type.in_(("RECEIPT", "REFILL"))).scalar() or 0.0
    losses = db.query(func.coalesce(func.sum(Transaction.litres), 0.0)).filter(
        Transaction.site_id == site_id, Transaction.tx_type == "LOSS").scalar() or 0.0

    return {
        "site": {
            "id": site.id, "kind": site.kind, "name": site.name, "bp_no": site.bp_no,
            "ro_type": site.ro_type, "region": site.region, "zone": site.zone,
            "address": site.address, "phone": site.phone, "lat": site.lat, "lon": site.lon,
            "image": f"/uploads/{site.image_path}" if site.image_path else None,
            "depot": None if not depot else {"id": depot.id, "name": depot.name},
        },
        "summary": {
            "tanks": len(tanks),
            "capacity": fmt_l(total_cap),
            "stock": fmt_l(total_stock),
            "remaining": fmt_l(max(0.0, total_cap - total_stock)),
            "utilisation": fmt_pct((total_stock / total_cap * 100) if total_cap else 0.0),
            "alerts": alerts,
            "connected_outlets": connected,
            "sales": fmt_l(sales), "receipts": fmt_l(receipts), "losses": fmt_l(losses),
        },
        "products": [{**p, "capacity": fmt_l(p["capacity"]), "stock": fmt_l(p["stock"])}
                     for p in by_product.values()],
        "tanks": tank_payload,
    }


@router.patch("/{site_id}/coordinates")
def update_coordinates(site_id: int, body: dict,
                       db: Session = Depends(get_db), user: User = Depends(require("admin"))):
    """
    Admin-only fix for a mis-plotted pin — corrects lat/lon from the app without
    a redeploy. Audited, and the outside-Pakistan flag is recomputed.
    """
    from ..seed import in_pakistan_bbox

    s = db.get(Site, site_id)
    if not s:
        raise HTTPException(status_code=404, detail="Site not found")
    try:
        lat, lon = float(body.get("lat")), float(body.get("lon"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="lat and lon must be numbers")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=422, detail="lat/lon out of range")

    before = {"lat": s.lat, "lon": s.lon, "flagged": s.coords_flagged}
    s.lat, s.lon = lat, lon
    s.coords_flagged = not in_pakistan_bbox(lat, lon)
    db.commit()
    record(db, user, "SITE_COORDS_UPDATE", "site", s.id,
           {"name": s.name, "before": before, "after": {"lat": lat, "lon": lon, "flagged": s.coords_flagged}})
    return {"ok": True, "lat": s.lat, "lon": s.lon, "coords_flagged": s.coords_flagged}


@router.post("", response_model=SiteOut, status_code=201)
def create_site(body: SiteCreate, db: Session = Depends(get_db), user: User = Depends(require("admin"))):
    s = Site(**body.model_dump())
    db.add(s)
    db.commit()
    db.refresh(s)
    record(db, user, "SITE_CREATE", "site", s.id, {"name": s.name, "kind": s.kind})
    return s
