"""
Seeds the database on first boot.

- 1,256 real retail outlets and 19 real depots (from seed_data.json).
- A starter set of fuel products. These are ORDINARY ROWS, not code:
  the operator can rename, recolour, reprice, disable, delete or add
  to them freely. Nothing about fuel types is hardcoded anywhere.
- Tanks per site, with each station linked to its nearest depot.

Idempotent: it does nothing if sites already exist.
"""
from __future__ import annotations

import json
import logging
import math
import random
from pathlib import Path

from sqlalchemy.orm import Session

from .config import settings
from .models import Product, Site, Tank, User
from .security import hash_password, verify_password

log = logging.getLogger("gop")

SEED_FILE = Path(__file__).parent / "seed_data.json"

STARTER_PRODUCTS = [
    {"name": "Premium Petrol", "code": "PMG", "category": "Motor Gasoline", "color": "#0f9d58", "price_per_unit": 272.50},
    {"name": "High Speed Diesel", "code": "HSD", "category": "Distillate", "color": "#f4a300", "price_per_unit": 278.90},
    {"name": "High Octane (HOBC)", "code": "HOBC", "category": "Motor Gasoline", "color": "#8b2fc9", "price_per_unit": 305.00},
]

STATION_CAPACITIES = [15000, 20000, 30000, 45000]
DEPOT_CAPACITIES = [500_000, 1_000_000, 2_000_000, 3_000_000]


def _haversine(a_lat, a_lon, b_lat, b_lon) -> float:
    R = 6371.0
    dlat = math.radians(b_lat - a_lat)
    dlon = math.radians(b_lon - a_lon)
    h = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(a_lat)) * math.cos(math.radians(b_lat)) * math.sin(dlon / 2) ** 2)
    return 2 * R * math.asin(math.sqrt(h))


def ensure_admin(db: Session) -> None:
    """
    Runs on EVERY boot — never skipped.

    The admin account must not depend on whether the network has been seeded,
    otherwise a half-seeded database locks you out permanently. .env is the
    source of truth: if the password there changes, the stored hash is updated.
    """
    email = settings.ADMIN_EMAIL.lower().strip()
    user = db.query(User).filter(User.email == email).first()

    if not user:
        db.add(User(
            email=email,
            full_name="System Administrator",
            role="admin",
            password_hash=hash_password(settings.ADMIN_PASSWORD),
        ))
        db.commit()
        log.info("admin created: %s", email)
        return

    # keep .env authoritative, and make sure the account can actually log in
    if not verify_password(settings.ADMIN_PASSWORD, user.password_hash):
        user.password_hash = hash_password(settings.ADMIN_PASSWORD)
        log.info("admin password updated from .env: %s", email)
    if user.role != "admin" or not user.is_active:
        user.role = "admin"
        user.is_active = True
        log.info("admin role/active restored: %s", email)
    db.commit()
    log.info("admin ready: %s", email)


# Pakistan bounding box (generous). Anything outside is a coordinate-entry
# error: flagged in the DB, warned in the log, and marked in the UI.
PK_LAT_MIN, PK_LAT_MAX = 23.5, 37.1
PK_LON_MIN, PK_LON_MAX = 60.8, 77.9


def in_pakistan_bbox(lat: float, lon: float) -> bool:
    return PK_LAT_MIN <= lat <= PK_LAT_MAX and PK_LON_MIN <= lon <= PK_LON_MAX


def flag_coordinate_outliers(db: Session) -> int:
    """
    Data-quality guard, run on every boot (cheap, idempotent): flag any site
    whose coordinates fall outside Pakistan's bounding box so bad data is
    visible instead of silently plotting in the wrong country.
    """
    flagged = 0
    for s in db.query(Site).all():
        bad = not in_pakistan_bbox(s.lat, s.lon)
        if bad and not s.coords_flagged:
            log.warning("coordinate outlier: site %s '%s' at (%s, %s) is outside Pakistan — flagged",
                        s.id, s.name, s.lat, s.lon)
        if s.coords_flagged != bad:
            s.coords_flagged = bad
        if bad:
            flagged += 1
    db.commit()
    if flagged:
        log.warning("coordinate guard: %d site(s) flagged for verification", flagged)
    return flagged


def seed(db: Session) -> None:
    ensure_admin(db)              # always
    seed_network(db)              # once
    flag_coordinate_outliers(db)  # always — data-quality guard


def seed_network(db: Session) -> None:
    if db.query(Site).count() > 0:
        return  # already seeded

    # ---- products ----
    products: list[Product] = []
    for p in STARTER_PRODUCTS:
        existing = db.query(Product).filter(Product.code == p["code"]).first()
        if existing:
            products.append(existing)
        else:
            obj = Product(**p)
            db.add(obj)
            products.append(obj)
    db.flush()

    if not SEED_FILE.exists():
        db.commit()
        return

    data = json.loads(SEED_FILE.read_text(encoding="utf-8"))

    # ---- depots ----
    depots: list[Site] = []
    for d in data.get("depots", []):
        s = Site(kind="depot", name=d["name"], lat=float(d["lat"]), lon=float(d["lon"]),
                 address=d.get("address") or "", region=d.get("region"))
        db.add(s)
        depots.append(s)
    db.flush()

    # ---- stations, each linked to its nearest depot ----
    stations: list[Site] = []
    for st in data.get("stations", []):
        try:
            lat, lon = float(st["lat"]), float(st["lon"])
        except (KeyError, TypeError, ValueError):
            continue

        nearest = min(depots, key=lambda d: _haversine(lat, lon, d.lat, d.lon)) if depots else None
        s = Site(
            kind="station",
            name=st.get("name") or "Unnamed outlet",
            bp_no=str(st.get("bp") or "") or None,
            ro_type=st.get("roType"),
            region=st.get("region") or st.get("city"),
            zone=st.get("zone"),
            address=st.get("address") or "",
            lat=lat, lon=lon,
            depot_id=nearest.id if nearest else None,
        )
        db.add(s)
        stations.append(s)
    db.flush()

    # ---- tanks (deterministic per site, so re-seeding a fresh DB is reproducible) ----
    active = [p for p in products if p.is_active] or products
    tanks: list[Tank] = []

    for s in depots:
        rnd = random.Random(f"depot:{s.id}")
        for i in range(rnd.randint(6, 12)):
            tanks.append(Tank(
                site_id=s.id, product_id=active[i % len(active)].id,
                tank_no=i + 1, name=f"Storage Tank {i + 1}",
                capacity=rnd.choice(DEPOT_CAPACITIES),
                safe_pct=35, critical_pct=15,
            ))

    for s in stations:
        rnd = random.Random(f"station:{s.id}")
        for i in range(rnd.randint(2, 4)):
            tanks.append(Tank(
                site_id=s.id, product_id=active[i % len(active)].id,
                tank_no=i + 1, name=f"UG Tank {i + 1}",
                capacity=rnd.choice(STATION_CAPACITIES),
                safe_pct=35, critical_pct=15,
            ))

    db.bulk_save_objects(tanks)
    db.commit()
