"""
Database bootstrap.

Alembic is the source of truth for the schema. This module makes the app
self-migrating on startup (`alembic upgrade head`) while staying robust on
SQLite with zero external services:

* Fresh database           -> `alembic upgrade head` builds the whole schema.
* Legacy DB (create_all,    -> it is stamped at the 0001 baseline that matches
  no alembic_version)          that schema, then migrated forward.
* Already-migrated DB      -> `upgrade head` is a clean no-op.

If Alembic is somehow unavailable, we fall back to `create_all` plus an
idempotent column check so the soft-delete filter never meets a missing column.
"""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import inspect, text

from .database import Base, engine

log = logging.getLogger("gop")

BACKEND_DIR = Path(__file__).resolve().parents[1]  # .../backend
BASELINE_REVISION = "0001_baseline"

# Tables carrying the SoftDeleteMixin columns (keep in sync with models.py).
_SOFT_DELETE_TABLES = ("users", "sites", "products", "tanks")


def _alembic_config():
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return cfg


def _run_alembic() -> None:
    from alembic import command

    tables = set(inspect(engine).get_table_names())
    cfg = _alembic_config()

    if tables and "alembic_version" not in tables:
        # A database created by Base.metadata.create_all before Alembic existed.
        # Its schema equals the 0001 baseline, so anchor it there rather than
        # re-running CREATE TABLE, then let later migrations move it forward.
        log.info("legacy database detected — stamping alembic baseline %s", BASELINE_REVISION)
        command.stamp(cfg, BASELINE_REVISION)

    command.upgrade(cfg, "head")
    log.info("alembic: database schema at head")


def _ensure_soft_delete_columns() -> None:
    """Fallback only: guarantee the soft-delete columns exist without Alembic."""
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    with engine.begin() as conn:
        for tbl in _SOFT_DELETE_TABLES:
            if tbl not in existing:
                continue
            cols = {c["name"] for c in insp.get_columns(tbl)}
            if "is_deleted" not in cols:
                conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN is_deleted BOOLEAN NOT NULL DEFAULT 0"))
            if "deleted_at" not in cols:
                conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN deleted_at TIMESTAMP NULL"))


def init_db() -> None:
    """Bring the database schema up to date. Never raises — the app must boot."""
    try:
        _run_alembic()
    except Exception:
        log.exception("alembic migration failed — falling back to create_all + column check")
        Base.metadata.create_all(bind=engine)
        try:
            _ensure_soft_delete_columns()
        except Exception:
            log.exception("could not ensure soft-delete columns exist")
