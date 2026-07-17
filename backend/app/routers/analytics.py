"""
Executive analytics.

All aggregation happens in SQL, not Python — this is what keeps the dashboard
fast when the network grows to thousands of outlets and tens of thousands of tanks.
The latest reading per tank is found with a window function on Postgres and a
correlated-max fallback on SQLite, so the same code runs in dev and prod.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from ..database import get_db
from ..models import Product, Site, Tank, TankReading, Transaction, User
from ..security import current_user
from ..services.format import litres as fmt_l, pct as fmt_pct

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _latest_reading_subq(db: Session):
    """Subquery giving one row per tank: its most recent reading."""
    newest = (
        select(
            TankReading.tank_id.label("tank_id"),
            func.max(TankReading.recorded_at).label("mx"),
        )
        .group_by(TankReading.tank_id)
        .subquery()
    )
    r = aliased(TankReading)
    return (
        select(r.tank_id, r.volume, r.water_mm, r.temperature_c)
        .join(newest, (r.tank_id == newest.c.tank_id) & (r.recorded_at == newest.c.mx))
        .subquery()
    )


@router.get("/overview")
def overview(db: Session = Depends(get_db), _: User = Depends(current_user)):
    stations = db.query(func.count(Site.id)).filter(Site.kind == "station", Site.is_active.is_(True)).scalar()
    depots = db.query(func.count(Site.id)).filter(Site.kind == "depot", Site.is_active.is_(True)).scalar()
    regions = db.query(func.count(func.distinct(Site.region))).filter(Site.region.is_not(None)).scalar()
    zones = db.query(func.count(func.distinct(Site.zone))).filter(Site.zone.is_not(None)).scalar()
    tanks = db.query(func.count(Tank.id)).filter(Tank.is_active.is_(True)).scalar()
    products = db.query(func.count(Product.id)).filter(Product.is_active.is_(True)).scalar()

    lr = _latest_reading_subq(db)
    totals = db.execute(
        select(
            func.coalesce(func.sum(Tank.capacity), 0.0),
            func.coalesce(func.sum(lr.c.volume), 0.0),
        ).select_from(Tank).outerjoin(lr, lr.c.tank_id == Tank.id).where(Tank.is_active.is_(True))
    ).one()
    capacity, stock = float(totals[0]), float(totals[1])

    return {
        "stations": stations, "depots": depots, "regions": regions, "zones": zones,
        "tanks": tanks, "products": products,
        "capacity": fmt_l(capacity), "stock": fmt_l(stock),
        "remaining": fmt_l(max(0.0, capacity - stock)),
        "utilisation": fmt_pct((stock / capacity * 100) if capacity else 0.0),
    }


@router.get("/by-product")
def by_product(db: Session = Depends(get_db), _: User = Depends(current_user)):
    """One KPI card per fuel product — capacity, stock, tanks, utilisation, sales."""
    lr = _latest_reading_subq(db)

    rows = db.execute(
        select(
            Product.id, Product.name, Product.code, Product.color, Product.price_per_unit,
            func.count(Tank.id),
            func.coalesce(func.sum(Tank.capacity), 0.0),
            func.coalesce(func.sum(lr.c.volume), 0.0),
        )
        .select_from(Product)
        .outerjoin(Tank, (Tank.product_id == Product.id) & (Tank.is_active.is_(True)))
        .outerjoin(lr, lr.c.tank_id == Tank.id)
        .where(Product.is_active.is_(True))
        .group_by(Product.id, Product.name, Product.code, Product.color, Product.price_per_unit)
        .order_by(Product.name)
    ).all()

    sales = dict(db.execute(
        select(Transaction.product_id, func.coalesce(func.sum(Transaction.litres), 0.0))
        .where(Transaction.tx_type == "SALE")
        .group_by(Transaction.product_id)
    ).all())

    out = []
    for pid, name, code, color, price, n_tanks, cap, stock in rows:
        cap, stock = float(cap), float(stock)
        out.append({
            "id": pid, "name": name, "code": code, "color": color, "price": price,
            "tanks": n_tanks, "capacity": fmt_l(cap), "stock": fmt_l(stock),
            "remaining": fmt_l(max(0.0, cap - stock)),
            "utilisation": fmt_pct((stock / cap * 100) if cap else 0.0),
            "sales": fmt_l(sales.get(pid, 0.0)),
        })
    return out


@router.get("/alerts")
def alerts(limit: int = 50, db: Session = Depends(get_db), _: User = Depends(current_user)):
    """Tanks at or below their critical threshold, worst first."""
    lr = _latest_reading_subq(db)
    level = (lr.c.volume / func.nullif(Tank.capacity, 0) * 100).label("level")

    rows = db.execute(
        select(Tank.id, Tank.name, Site.id, Site.name, Product.name, Product.color,
               lr.c.volume, Tank.capacity, level, lr.c.water_mm)
        .select_from(Tank)
        .join(lr, lr.c.tank_id == Tank.id)
        .join(Site, Site.id == Tank.site_id)
        .outerjoin(Product, Product.id == Tank.product_id)
        .where(Tank.is_active.is_(True), level <= Tank.critical_pct)
        .order_by(level)
        .limit(limit)
    ).all()

    return [
        {"tank_id": t_id, "tank": t_name, "site_id": s_id, "site": s_name,
         "product": p_name, "color": p_color, "volume": float(vol or 0),
         "capacity": float(cap), "level": float(lvl or 0), "water_mm": float(w or 0)}
        for t_id, t_name, s_id, s_name, p_name, p_color, vol, cap, lvl, w in rows
    ]
