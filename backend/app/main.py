import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .config import settings
from .database import SessionLocal
from .db_init import init_db
from .models import Tank
from .routers import (
    analytics, atg, auth, inventory, manual_atg, media, products, routing, sites, tanks,
)
from .seed import seed
from .services import ratelimit
from .services.atg import prune_readings, simulate_reading

# Content Security Policy — allows only the app's own origin plus the specific
# CDNs it actually uses (Leaflet, map tiles, Google Fonts). No 'unsafe-inline'
# for scripts (inline handlers were removed), so injected script can't run.
CSP = (
    "default-src 'self'; "
    "script-src 'self' https://unpkg.com; "
    "style-src 'self' 'unsafe-inline' https://unpkg.com https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: https://*.basemaps.cartocdn.com https://*.tile.openstreetmap.org "
    "https://server.arcgisonline.com https://unpkg.com; "
    "connect-src 'self'; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'none'; form-action 'self'"
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("gop")


async def simulator_loop() -> None:
    """
    DEV/DEMO ONLY. Writes synthetic gauge readings so the platform is usable
    before real ATG hardware is connected. Disabled by ATG_SIMULATOR=false.
    """
    log.warning("ATG SIMULATOR IS ON — readings are synthetic. Set ATG_SIMULATOR=false in production.")
    tick = 0
    offset = 0
    while True:
        try:
            db = SessionLocal()
            try:
                tank_list = db.execute(
                    select(Tank).where(Tank.is_active.is_(True)).order_by(Tank.id)
                ).scalars().all()
                # Rotating window: only a sample of tanks gets a fresh reading per
                # tick, so the whole fleet cycles through without flooding the DB.
                n = len(tank_list)
                take = min(settings.ATG_SAMPLE_PER_TICK, n) if n else 0
                batch = [tank_list[(offset + i) % n] for i in range(take)] if n else []
                offset = (offset + take) % n if n else 0
                db.bulk_save_objects([simulate_reading(t) for t in batch])
                db.commit()
                log.info("simulator: wrote %d/%d readings (rotating sample)", len(batch), n)
                tick += 1
                # Prune shortly after boot (tick 1) and then periodically — in the
                # background worker so startup never blocks on a big delete.
                if tick == 1 or tick % settings.PRUNE_EVERY_TICKS == 0:
                    removed = prune_readings(db, settings.READING_RETENTION_PER_TANK)
                    if removed:
                        log.info("simulator: pruned %d old readings", removed)
            finally:
                db.close()
        except Exception as exc:  # never let the worker kill the app
            log.exception("simulator tick failed: %s", exc)
        await asyncio.sleep(settings.ATG_TICK_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Refuse to boot in production with a default/placeholder secret key.
    if settings.is_production and settings.secret_is_default:
        raise RuntimeError(
            "Refusing to start in production with a default SECRET_KEY. "
            "Set a strong, unique SECRET_KEY in the environment."
        )

    # Alembic-managed schema (migrations run on startup). See app/db_init.py.
    init_db()

    db = SessionLocal()
    try:
        seed(db)
        log.info("database ready")
    except Exception as exc:
        log.exception("seeding failed: %s", exc)
        db.rollback()
    finally:
        db.close()

    task = asyncio.create_task(simulator_loop()) if settings.ATG_SIMULATOR else None
    try:
        yield
    finally:
        if task:
            task.cancel()


app = FastAPI(
    title="Gas & Oil Pakistan — Retail Network Intelligence",
    description="Fuel retail network, tank management, inventory and ATG platform.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # Rate-limit mutating requests per client IP (login has its own tighter limit).
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and \
            not request.url.path.startswith("/api/auth/login"):
        ip = request.client.host if request.client else ""
        ok, retry = ratelimit.check(f"mut:{ip}", settings.MUTATION_RATE_MAX,
                                    settings.MUTATION_RATE_WINDOW_SECONDS)
        if not ok:
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded. Slow down."},
                                headers={"Retry-After": str(retry)})

    response = await call_next(request)

    # Cache policy: the frontend has no build step / content hashes, so the app
    # shell must be revalidated or users get stale JS after an update (ETag makes
    # that a cheap 304). Uploaded images have uuid filenames => immutable.
    path = request.url.path
    if path.startswith("/uploads/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif not path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = CSP
    if settings.ENABLE_HSTS:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# ---- graceful error handling: never leak a stack trace to the client ----
@app.exception_handler(SQLAlchemyError)
async def db_error(request: Request, exc: SQLAlchemyError):
    log.exception("database error on %s: %s", request.url.path, exc)
    return JSONResponse(status_code=500, content={"detail": "A database error occurred."})


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s: %s", request.url.path, exc)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong. Please try again."})


@app.get("/api/health")
def health():
    return {"status": "ok", "atg_mode": "SIMULATED" if settings.ATG_SIMULATOR else "LIVE"}


for r in (auth.router, products.router, sites.router, tanks.router,
          inventory.router, atg.router, analytics.router, manual_atg.router, media.router,
          routing.router):
    app.include_router(r)


# ---- serve uploaded depot images (read-only, dedicated dir) ----
UPLOAD_DIR = settings.upload_path
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")


# ---- serve the frontend (single-container deploy) ----
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
if FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND), html=True), name="frontend")
