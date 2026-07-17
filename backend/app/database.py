from datetime import datetime

from sqlalchemy import Boolean, DateTime, create_engine, event
from sqlalchemy.orm import (
    DeclarativeBase, Mapped, Session, mapped_column, sessionmaker, with_loader_criteria,
)

from .config import settings

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,
    future=True,
)

if settings.DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _record):
        # WAL lets readers run during a write; busy_timeout makes concurrent
        # writers wait instead of failing with "database is locked" (the
        # simulator writes thousands of rows on every tick).
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=8000")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    pass


class SoftDeleteMixin:
    """
    Opt-in soft delete. Models that inherit this gain `is_deleted` / `deleted_at`
    columns and are automatically excluded from ordinary SELECTs (see the
    do_orm_execute hook below). To include deleted rows in a specific query use
    `.execution_options(include_deleted=True)`.

    Append-only / ledger tables (readings, transactions, audit) deliberately do
    NOT use this — their rows are never deleted.
    """
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def soft_delete(self) -> None:
        from .models import utcnow
        self.is_deleted = True
        self.deleted_at = utcnow()


@event.listens_for(Session, "do_orm_execute")
def _skip_soft_deleted(state) -> None:
    """
    Transparently append `is_deleted = false` to every ORM SELECT that touches a
    SoftDeleteMixin entity, unless the query opts out with include_deleted=True.
    Column/relationship lazy-loads are left alone so eager loading still works.
    """
    if (
        state.is_select
        and not state.is_column_load
        and not state.is_relationship_load
        and not state.execution_options.get("include_deleted", False)
    ):
        state.statement = state.statement.options(
            with_loader_criteria(
                SoftDeleteMixin,
                lambda cls: cls.is_deleted == False,  # noqa: E712 — SQLAlchemy needs == False
                include_aliases=True,
            )
        )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
