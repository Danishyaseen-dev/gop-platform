from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    email: str
    full_name: str = ""


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: str
    site_id: int | None = None
    is_active: bool


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    full_name: str = ""
    role: str = "viewer"
    site_id: int | None = None


# ---------- products ----------
class ProductBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=30)
    category: str = ""
    color: str = "#0f9d58"
    unit: str = "Litres"
    price_per_unit: float = 0.0
    is_active: bool = True


class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseModel):
    name: str | None = None
    code: str | None = None
    category: str | None = None
    color: str | None = None
    unit: str | None = None
    price_per_unit: float | None = None
    is_active: bool | None = None


class ProductOut(ORM, ProductBase):
    id: int
    updated_at: datetime


# ---------- sites ----------
class SiteOut(ORM):
    id: int
    kind: str
    name: str
    bp_no: str | None = None
    ro_type: str | None = None
    region: str | None = None
    zone: str | None = None
    address: str | None = None
    phone: str | None = None
    lat: float
    lon: float
    depot_id: int | None = None


class SiteCreate(BaseModel):
    kind: str = "station"
    name: str
    bp_no: str | None = None
    ro_type: str | None = None
    region: str | None = None
    zone: str | None = None
    address: str | None = None
    phone: str | None = None
    lat: float
    lon: float
    depot_id: int | None = None


# ---------- tanks ----------
class TankBase(BaseModel):
    tank_no: int
    name: str
    capacity: float = Field(gt=0)
    product_id: int | None = None
    safe_pct: float = 35
    critical_pct: float = 15
    is_active: bool = True


class TankCreate(TankBase):
    pass


class TankUpdate(BaseModel):
    name: str | None = None
    capacity: float | None = None
    safe_pct: float | None = None
    critical_pct: float | None = None
    is_active: bool | None = None


class Reassign(BaseModel):
    product_id: int
    admin_override: bool = False


class Reading(BaseModel):
    volume: float
    water_mm: float = 0
    temperature_c: float = 0
    density: float = 0
    level_pct: float = 0
    ullage: float = 0
    remaining: float = 0
    safe_litres: float = 0
    critical_litres: float = 0
    status: str = "normal"
    health: int = 100
    loss_alert: bool = False
    source: str = "simulated"
    recorded_at: datetime | None = None


class TankOut(ORM, TankBase):
    id: int
    site_id: int
    updated_at: datetime
    product: ProductOut | None = None
    reading: Reading | None = None


class AssignmentOut(ORM):
    id: int
    from_product_id: int | None
    to_product_id: int | None
    residual_litres: float
    admin_override: bool
    changed_by: str
    changed_at: datetime


# ---------- ATG ingest (real hardware feed) ----------
class IngestItem(BaseModel):
    tank_id: int
    volume: float
    water_mm: float = 0
    temperature_c: float = 0
    density: float = 0
    recorded_at: datetime | None = None


class IngestBatch(BaseModel):
    readings: list[IngestItem]


# ---------- transactions ----------
class TxCreate(BaseModel):
    tank_id: int | None = None
    product_id: int | None = None
    tx_type: str
    litres: float
    unit_price: float = 0
    note: str = ""


class TxOut(ORM):
    id: int
    site_id: int
    tank_id: int | None
    product_id: int | None
    tx_type: str
    litres: float
    unit_price: float
    note: str
    created_by: str
    created_at: datetime


class AuditOut(ORM):
    id: int
    action: str
    entity: str
    entity_id: str
    detail: str
    actor: str
    created_at: datetime


# ---------- manual ATG (depot readings) ----------
class ManualReadingCreate(BaseModel):
    tank_id: int
    product_id: int | None = None
    opening_stock_l: float = Field(ge=0)
    received_l: float = Field(default=0, ge=0)
    issued_l: float = Field(default=0, ge=0)
    current_stock_l: float = Field(ge=0)
    water_mm: float | None = None
    temperature_c: float | None = None
    density: float | None = None
    reading_at: datetime | None = None
    remarks: str = ""
    submit: bool = False  # true = go straight to 'submitted', false = save as 'draft'


class ManualCorrection(BaseModel):
    """A correction supersedes an existing reading with fresh figures."""
    opening_stock_l: float = Field(ge=0)
    received_l: float = Field(default=0, ge=0)
    issued_l: float = Field(default=0, ge=0)
    current_stock_l: float = Field(ge=0)
    water_mm: float | None = None
    temperature_c: float | None = None
    density: float | None = None
    reading_at: datetime | None = None
    remarks: str = ""
