"""Alembic environment.

Reuses the application's own engine + metadata so migrations always target the
same database as the app and never drift from the models. `render_as_batch` is
on so ALTER TABLE works on SQLite (its native ALTER is limited).
"""
from __future__ import annotations

from alembic import context

# Import the app's metadata + engine. env.py runs with backend/ on sys.path
# (prepend_sys_path=. in alembic.ini, and the app package is importable when
# migrations are triggered from within the running app).
from app.config import settings
from app.database import Base, engine
import app.models  # noqa: F401 — registers all tables on Base.metadata

config = context.config
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
