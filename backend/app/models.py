from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Index
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base, SoftDeleteMixin


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(SoftDeleteMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    # admin | manager | viewer
    role: Mapped[str] = mapped_column(String(20), default="viewer", index=True)
    # a manager may be scoped to a single site; null = all sites
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id", ondelete="SET NULL"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Site(SoftDeleteMixin, Base):
    """A retail outlet or a depot/terminal."""
    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)  # station | depot
    name: Mapped[str] = mapped_column(String(255), index=True)
    bp_no: Mapped[str | None] = mapped_column(String(50), index=True, nullable=True)
    ro_type: Mapped[str | None] = mapped_column(String(50), nullable=True)  # Dealer / COCO / Aramco
    region: Mapped[str | None] = mapped_column(String(120), index=True, nullable=True)
    zone: Mapped[str | None] = mapped_column(String(120), index=True, nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    depot_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id", ondelete="SET NULL"), nullable=True)
    # stored filename of an uploaded depot image (served from /uploads); null = use placeholder
    image_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # data-quality guard: True when lat/lon falls outside Pakistan's bounding
    # box — surfaced in the UI as "coordinates need verification"
    coords_flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    tanks: Mapped[list["Tank"]] = relationship(back_populates="site", cascade="all, delete-orphan")

    __table_args__ = (Index("ix_sites_kind_region", "kind", "region"),)


class Product(SoftDeleteMixin, Base):
    """Fuel product. Fully dynamic — nothing about fuel types is hardcoded."""
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    category: Mapped[str] = mapped_column(String(80), default="")
    color: Mapped[str] = mapped_column(String(20), default="#0f9d58")
    unit: Mapped[str] = mapped_column(String(20), default="Litres")
    price_per_unit: Mapped[float] = mapped_column(Float, default=0.0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Tank(SoftDeleteMixin, Base):
    __tablename__ = "tanks"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=True)

    tank_no: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    capacity: Mapped[float] = mapped_column(Float)             # litres
    safe_pct: Mapped[float] = mapped_column(Float, default=35)
    critical_pct: Mapped[float] = mapped_column(Float, default=15)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    site: Mapped["Site"] = relationship(back_populates="tanks")
    product: Mapped["Product | None"] = relationship()

    __table_args__ = (UniqueConstraint("site_id", "tank_no", name="uq_tank_site_no"),)


class TankReading(Base):
    """Latest + historical ATG gauge readings."""
    __tablename__ = "tank_readings"

    id: Mapped[int] = mapped_column(primary_key=True)
    tank_id: Mapped[int] = mapped_column(ForeignKey("tanks.id", ondelete="CASCADE"), index=True)
    volume: Mapped[float] = mapped_column(Float)            # litres
    water_mm: Mapped[float] = mapped_column(Float, default=0)
    temperature_c: Mapped[float] = mapped_column(Float, default=0)
    density: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(20), default="simulated")  # simulated | atg | manual
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    __table_args__ = (Index("ix_reading_tank_time", "tank_id", "recorded_at"),)


class TankAssignment(Base):
    """History of product reassignment on a tank."""
    __tablename__ = "tank_assignments"

    id: Mapped[int] = mapped_column(primary_key=True)
    tank_id: Mapped[int] = mapped_column(ForeignKey("tanks.id", ondelete="CASCADE"), index=True)
    from_product_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_product_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    residual_litres: Mapped[float] = mapped_column(Float, default=0)
    admin_override: Mapped[bool] = mapped_column(Boolean, default=False)
    changed_by: Mapped[str] = mapped_column(String(255), default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Transaction(Base):
    """Inventory ledger. Every stock movement is recorded."""
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    tank_id: Mapped[int | None] = mapped_column(ForeignKey("tanks.id", ondelete="SET NULL"), nullable=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), nullable=True, index=True)

    # RECEIPT | SALE | REFILL | TRANSFER | LOSS | ADJUSTMENT
    tx_type: Mapped[str] = mapped_column(String(20), index=True)
    litres: Mapped[float] = mapped_column(Float, default=0)
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str] = mapped_column(String(60), default="")
    entity_id: Mapped[str] = mapped_column(String(60), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# Manual ATG reading lifecycle
MANUAL_STATUSES = ("draft", "submitted", "verified", "corrected")


class ManualReading(SoftDeleteMixin, Base):
    """
    Manual dip/gauge reading for DEPOT tanks, which have no automatic gauging.

    History is preserved — rows are never overwritten. A correction is a NEW row
    whose `corrects_id` references the original; approving (verifying) the
    correction flips the original's status to 'corrected'. All quantities are
    Litres.
    """
    __tablename__ = "manual_readings"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"), index=True)
    tank_id: Mapped[int] = mapped_column(ForeignKey("tanks.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True)

    opening_stock_l: Mapped[float] = mapped_column(Float, default=0)
    received_l: Mapped[float] = mapped_column(Float, default=0)
    issued_l: Mapped[float] = mapped_column(Float, default=0)
    current_stock_l: Mapped[float] = mapped_column(Float, default=0)

    water_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    density: Mapped[float | None] = mapped_column(Float, nullable=True)

    reading_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    entered_by: Mapped[str] = mapped_column(String(255), default="")
    verified_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # draft | submitted | verified | corrected
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    remarks: Mapped[str] = mapped_column(Text, default="")

    # set on a correction row; points at the reading it supersedes
    corrects_id: Mapped[int | None] = mapped_column(
        ForeignKey("manual_readings.id", ondelete="SET NULL"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (Index("ix_manual_tank_status_time", "tank_id", "status", "reading_at"),)

    @property
    def expected_stock_l(self) -> float:
        """Book stock: opening + received − issued."""
        return (self.opening_stock_l or 0) + (self.received_l or 0) - (self.issued_l or 0)

    @property
    def variance_l(self) -> float:
        """Physical (entered) minus expected. Negative = shortage."""
        return (self.current_stock_l or 0) - self.expected_stock_l


class LoginAttempt(Base):
    """Every login attempt — success or failure — for monitoring + forensics."""
    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True, default="")
    ip: Mapped[str] = mapped_column(String(64), default="", index=True)
    user_agent: Mapped[str] = mapped_column(String(400), default="")
    success: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    reason: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AuthSession(Base):
    """
    A refresh-token session. The refresh token is stored only as a SHA-256 hash;
    the raw value lives with the client. Rotated on every refresh, revocable, and
    subject to absolute expiry + idle timeout.
    """
    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    device_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(400), default="")
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
