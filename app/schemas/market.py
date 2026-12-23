"""Skema Pydantic untuk harga pangan & monitoring scraper (FR-23, FR-31)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    MarketMenuCategory,
    PriceSourceType,
    PriceStatus,
    ScraperStatus,
    VerificationStatus,
)


# --------------------------------------------------------------------------
# Harga pangan
# --------------------------------------------------------------------------
class PriceCreate(BaseModel):
    ingredient_id: int
    price: float = Field(gt=0)
    unit: str = Field(default="kg", max_length=40)
    recorded_date: date | None = None
    source_type: PriceSourceType = PriceSourceType.MANUAL
    source: str = Field(min_length=2, max_length=150)
    region_id: int | None = None
    status: PriceStatus = PriceStatus.PENDING
    # Metadata sumber & normalisasi (5B.3.23)
    source_name: str | None = Field(default=None, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_date: date | None = None
    collected_at: datetime | None = None
    original_price: float | None = Field(default=None, gt=0)
    original_unit: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=160)
    verification_status: VerificationStatus | None = None
    expires_at: date | None = None
    normalization_note: str | None = Field(default=None, max_length=255)
    is_active: bool = True


class PriceUpdate(BaseModel):
    price: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, min_length=2, max_length=150)
    status: PriceStatus | None = None
    recorded_date: date | None = None
    region_id: int | None = None
    source_name: str | None = Field(default=None, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_date: date | None = None
    collected_at: datetime | None = None
    original_price: float | None = Field(default=None, gt=0)
    original_unit: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=160)
    verification_status: VerificationStatus | None = None
    expires_at: date | None = None
    normalization_note: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None


class PriceVerifyRequest(BaseModel):
    status: PriceStatus
    verification_status: VerificationStatus | None = None
    note: str | None = Field(default=None, max_length=255)


class PriceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ingredient_id: int
    ingredient_name: str = ""
    region_id: int | None = None
    price: float
    unit: str
    recorded_date: date
    source_type: PriceSourceType
    source: str
    status: PriceStatus
    source_url: str | None = None
    wilayah_administratif: str | None = None
    wilayah_operasional: str | None = None
    basis_harga: str | None = None
    eligibility_harga: str | None = None
    data_status: str | None = None
    price_basis: str | None = None
    dataset_version: str | None = None
    source_name: str | None = None
    source_date: date | None = None
    collected_at: datetime | None = None
    original_price: float | None = None
    original_unit: str | None = None
    normalized_price: float | None = None
    normalized_unit: str | None = None
    location: str | None = None
    verification_status: str | None = None
    expires_at: date | None = None
    normalization_note: str | None = None
    is_active: bool = True
    effective_status: str | None = None
    created_at: datetime


# --------------------------------------------------------------------------
# Log scraper
# --------------------------------------------------------------------------
class ScraperRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    status: ScraperStatus
    items_count: int
    error_message: str | None = None


class ScraperRunCreate(BaseModel):
    source: str = Field(min_length=2, max_length=150)
    status: ScraperStatus = ScraperStatus.SUCCESS
    items_count: int = Field(default=0, ge=0)
    error_message: str | None = None


# --------------------------------------------------------------------------
# Harga pasar hasil scraping SISKAPERBAPO
# --------------------------------------------------------------------------
class EngineIngredientOut(BaseModel):
    id: int
    code: str | None = None
    name: str
    unit: str


class ScrapedPriceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tanggal: date
    wilayah: str
    komoditas: str
    satuan: str
    harga: float
    source: str
    source_url: str | None = None
    status: PriceStatus = PriceStatus.PENDING
    ingredient_id: int | None = None
    ingredient_name: str | None = None
    verified_by: int | None = None
    verified_by_name: str | None = None
    verified_at: datetime | None = None
    verification_note: str | None = None
    price_id: int | None = None
    engine_unit: str | None = None
    used_for_engine: bool = False
    source_name: str | None = None
    source_type: str | None = None
    source_date: date | None = None
    collected_at: datetime | None = None
    original_price: float | None = None
    original_unit: str | None = None
    normalized_price: float | None = None
    normalized_unit: str | None = None
    location: str | None = None
    verification_status: str | None = None
    expires_at: date | None = None
    normalization_note: str | None = None
    created_at: datetime
    updated_at: datetime


class ScrapedPriceListOut(BaseModel):
    items: list[ScrapedPriceOut]
    last_updated: datetime | None = None
    schedule_time: str
    schedule_timezone: str
    regions: list[str] = []
    ingredients: list[EngineIngredientOut] = []


class ScrapedPriceVerifyRequest(BaseModel):
    status: PriceStatus
    ingredient_id: int | None = None
    note: str | None = Field(default=None, max_length=255)


class ScrapedPriceVerifyOut(BaseModel):
    item: ScrapedPriceOut
    used_for_engine: bool = False
    price_id: int | None = None
    menus_recalculated: int = 0
    message: str


class ScrapeRefreshOut(BaseModel):
    run_id: int
    status: ScraperStatus
    tanggal: date
    items_count: int
    inserted: int
    updated: int
    unchanged: int
    per_region: dict[str, int]
    errors: list[str]
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_updated: datetime | None = None


# --------------------------------------------------------------------------
# Harga makanan siap santap (domain terpisah, DISPLAY_ONLY)
# --------------------------------------------------------------------------
class MarketVendorCreate(BaseModel):
    vendor_name: str = Field(min_length=2, max_length=160)
    vendor_type: str = Field(default="WARUNG_MAKAN", pattern="^WARUNG_MAKAN$")
    kabupaten_kota: str | None = Field(default=None, max_length=96)
    kecamatan: str | None = Field(default=None, max_length=96)
    desa_kelurahan: str | None = Field(default=None, max_length=96)
    address: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=160)
    wilayah_operasional: str = Field(default="MADIUN_LOCAL", max_length=32)
    source_name: str = Field(min_length=2, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_type: str = Field(min_length=2, max_length=32)
    source_date: date | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    notes: str | None = None


class MarketVendorUpdate(BaseModel):
    vendor_name: str | None = Field(default=None, min_length=2, max_length=160)
    vendor_type: str | None = Field(default=None, pattern="^WARUNG_MAKAN$")
    kabupaten_kota: str | None = Field(default=None, max_length=96)
    kecamatan: str | None = Field(default=None, max_length=96)
    desa_kelurahan: str | None = Field(default=None, max_length=96)
    address: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=160)
    wilayah_operasional: str | None = Field(default=None, max_length=32)
    source_name: str | None = Field(default=None, min_length=2, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_type: str | None = Field(default=None, min_length=2, max_length=32)
    source_date: date | None = None
    verification_status: VerificationStatus | None = None
    vendor_status: str | None = Field(default=None, max_length=24)
    is_active: bool | None = None
    notes: str | None = None


class MarketVendorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vendor_name: str
    vendor_type: str
    kabupaten_kota: str | None = None
    kecamatan: str | None = None
    desa_kelurahan: str | None = None
    address: str | None = None
    location: str | None = None
    wilayah_operasional: str
    source_name: str
    source_url: str | None = None
    source_type: str
    source_date: date | None = None
    collected_at: datetime | None = None
    verification_status: str
    vendor_status: str
    is_active: bool
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class MarketMenuCreate(BaseModel):
    vendor_id: int
    vendor_menu_name: str = Field(min_length=1, max_length=200)
    standardized_menu_name: str | None = Field(default=None, max_length=120)
    menu_category: MarketMenuCategory
    menu_form: Literal["KOMPONEN_TUNGGAL", "PAKET_LENGKAP", "PAKET_SEBAGIAN", "UNKNOWN"] = "UNKNOWN"
    serving_description: str | None = Field(default=None, max_length=255)
    portion_weight_g: float | None = Field(default=None, gt=0)
    availability_status: Literal["AVAILABLE", "NOT_AVAILABLE", "UNKNOWN"] = "AVAILABLE"
    source_name: str = Field(min_length=2, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_type: str = Field(min_length=2, max_length=32)
    source_date: date | None = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    notes: str | None = None


class MarketMenuUpdate(BaseModel):
    vendor_id: int | None = None
    vendor_menu_name: str | None = Field(default=None, min_length=1, max_length=200)
    standardized_menu_name: str | None = Field(default=None, max_length=120)
    menu_category: MarketMenuCategory | None = None
    menu_form: Literal["KOMPONEN_TUNGGAL", "PAKET_LENGKAP", "PAKET_SEBAGIAN", "UNKNOWN"] | None = None
    serving_description: str | None = Field(default=None, max_length=255)
    portion_weight_g: float | None = Field(default=None, gt=0)
    availability_status: Literal["AVAILABLE", "NOT_AVAILABLE", "UNKNOWN"] | None = None
    source_name: str | None = Field(default=None, min_length=2, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_type: str | None = Field(default=None, min_length=2, max_length=32)
    source_date: date | None = None
    verification_status: VerificationStatus | None = None
    is_active: bool | None = None
    notes: str | None = None


class MarketMenuOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vendor_id: int
    vendor_name: str = ""
    vendor_type: str = ""
    kabupaten_kota: str | None = None
    vendor_menu_name: str
    standardized_menu_name: str | None = None
    menu_category: str
    menu_form: str
    serving_description: str | None = None
    portion_weight_g: float | None = None
    availability_status: str
    source_name: str
    source_url: str | None = None
    source_type: str
    source_date: date | None = None
    collected_at: datetime | None = None
    verification_status: str
    is_active: bool
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class MarketObservationCreate(BaseModel):
    market_menu_id: int
    observed_price_idr: int = Field(gt=0, le=10_000_000)
    original_unit: str = Field(default="porsi", max_length=40)
    source_name: str = Field(min_length=2, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_type: str = Field(min_length=2, max_length=32)
    source_date: date | None = None
    location: str | None = Field(default=None, max_length=160)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    notes: str | None = None


class MarketObservationUpdate(BaseModel):
    observed_price_idr: int | None = Field(default=None, gt=0, le=10_000_000)
    original_unit: str | None = Field(default=None, max_length=40)
    source_name: str | None = Field(default=None, min_length=2, max_length=160)
    source_url: str | None = Field(default=None, max_length=255)
    source_type: str | None = Field(default=None, min_length=2, max_length=32)
    source_date: date | None = None
    location: str | None = Field(default=None, max_length=160)
    verification_status: VerificationStatus | None = None
    notes: str | None = None
    reason: str | None = Field(default=None, max_length=255)


class MarketObservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    market_menu_id: int
    vendor_id: int | None = None
    vendor_name: str = ""
    vendor_type: str = ""
    vendor_menu_name: str = ""
    standardized_menu_name: str | None = None
    menu_category: str = ""
    menu_form: str = ""
    serving_description: str | None = None
    observed_price_idr: int
    original_price: float
    original_unit: str
    normalized_price: float | None = None
    normalized_unit: str | None = None
    normalization_note: str | None = None
    location: str | None = None
    source_name: str
    source_url: str | None = None
    source_type: str
    source_date: date | None = None
    collected_at: datetime | None = None
    verification_status: str
    effective_status: str | None = None
    expires_at: date | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class MarketStatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    observation_id: int
    from_status: str | None = None
    to_status: str
    reason: str
    changed_by: int | None = None
    changed_at: datetime


class PublicMarketPriceOut(BaseModel):
    id: int
    vendor_id: int
    vendor_name: str
    vendor_type: str
    kabupaten_kota: str | None = None
    location: str | None = None
    vendor_menu_name: str
    standardized_menu_name: str | None = None
    menu_category: str
    menu_form: str
    serving_description: str | None = None
    observed_price_idr: int
    original_unit: str
    normalized_price: float | None = None
    normalized_unit: str | None = None
    source_name: str
    source_url: str | None = None
    source_type: str
    source_date: date | None = None
    collected_at: datetime | None = None
    verification_status: str
    effective_status: str | None = None
    expires_at: date | None = None
    notes: str | None = None


class PriceHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    price_id: int | None = None
    ingredient_id: int
    price: float
    unit: str
    recorded_date: date
    source: str
    source_type: PriceSourceType
    status: str
    action: str
    changed_by: int | None = None
    changed_at: datetime


class ScrapedPriceEditRequest(BaseModel):
    harga: float | None = Field(default=None, gt=0, le=100_000_000)
    satuan: str | None = Field(default=None, min_length=1, max_length=40)
    ingredient_id: int | None = None
    note: str | None = Field(default=None, max_length=255)


# --------------------------------------------------------------------------
# Statistik dashboard admin (dihitung dari database)
# --------------------------------------------------------------------------
class AdminStatsOut(BaseModel):
    ingredients: int = 0
    recipes: int = 0
    pending_prices: int = 0
    approved_prices: int = 0
    users: int = 0
    scraper_failures: int = 0
