"""Model domain harga makanan siap santap (terpisah dari tabel bahan `prices`).

Tabel berprefix ``market_`` tidak dibaca oleh mesin rekomendasi/SAW/GGL.
Observasi harga append-only; koreksi/penolakan lewat status + histori.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class MarketVendor(Base):
    __tablename__ = "market_vendors"
    __table_args__ = (
        UniqueConstraint("import_key", name="uq_market_vendor_import_key"),
        Index("ix_market_vendors_wilayah", "kabupaten_kota", "vendor_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    import_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    vendor_name: Mapped[str] = mapped_column(String(160), nullable=False)
    vendor_type: Mapped[str] = mapped_column(String(32), nullable=False, server_default="WARUNG_MAKAN")
    kabupaten_kota: Mapped[str | None] = mapped_column(String(96), nullable=True)
    kecamatan: Mapped[str | None] = mapped_column(String(96), nullable=True)
    desa_kelurahan: Mapped[str | None] = mapped_column(String(96), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    wilayah_operasional: Mapped[str] = mapped_column(String(32), nullable=False, server_default="MADIUN_LOCAL")
    source_name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="UNVERIFIED")
    vendor_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="ACTIVE_OBSERVED")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="1", default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )


class MarketMenu(Base):
    __tablename__ = "market_menus"
    __table_args__ = (
        UniqueConstraint("vendor_id", "vendor_menu_name", name="uq_market_menu_vendor_name"),
        UniqueConstraint("import_key", name="uq_market_menu_import_key"),
        Index("ix_market_menus_kategori", "menu_category"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    import_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    vendor_id: Mapped[int] = mapped_column(
        ForeignKey("market_vendors.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    vendor_menu_name: Mapped[str] = mapped_column(String(200), nullable=False)
    standardized_menu_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    menu_category: Mapped[str] = mapped_column(String(32), nullable=False)
    menu_form: Mapped[str] = mapped_column(String(24), nullable=False, server_default="UNKNOWN")
    serving_description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    portion_weight_g: Mapped[Decimal | None] = mapped_column(Numeric(8, 1), nullable=True)
    availability_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="AVAILABLE")
    source_name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="UNVERIFIED")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="1", default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )


class MarketPriceObservation(Base):
    __tablename__ = "market_price_observations"
    __table_args__ = (
        UniqueConstraint("import_key", name="uq_market_observation_import_key"),
        Index("ix_market_obs_menu_status", "market_menu_id", "verification_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    import_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    market_menu_id: Mapped[int] = mapped_column(
        ForeignKey("market_menus.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    observed_price_idr: Mapped[int] = mapped_column(Integer, nullable=False)
    original_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    original_unit: Mapped[str] = mapped_column(String(40), nullable=False, server_default="porsi")
    normalized_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    normalized_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    normalization_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    source_name: Mapped[str] = mapped_column(String(160), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verification_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="UNVERIFIED")
    expires_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )


class MarketPriceStatusHistory(Base):
    __tablename__ = "market_price_status_history"
    __table_args__ = (Index("ix_market_status_history_obs", "observation_id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("market_price_observations.id", ondelete="CASCADE"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    changed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
