"""Model harga pangan, verifikasi, histori, dan log scraper.

Mengacu SKPL V4 Final Tabel 6.9 (prices), 6.10 (price_verifications),
6.11 (price_history), 6.20 (scraper_runs).

Catatan: `price_history` bersifat append-only (NFR-06) — aplikasi tidak
menyediakan UPDATE/DELETE.
"""

from __future__ import annotations

from datetime import date, datetime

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
from app.models.enums import (
    PriceSourceType,
    PriceStatus,
    PriceVerificationStatus,
    ScraperStatus,
    enum_column,
)


class Price(Base):
    __tablename__ = "prices"
    __table_args__ = (
        Index("ix_prices_lookup", "ingredient_id", "region_id", "recorded_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    region_id: Mapped[int | None] = mapped_column(
        ForeignKey("regions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False, server_default="kg")
    # --- Kemasan & basis harga (Dataset V2) ---
    # Ukuran kemasan hanya diisi bila harga memang per kemasan; jangan menebak.
    package_size: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    package_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # gross / net_edible / processed. Menentukan apakah BDD boleh diterapkan.
    price_basis: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # verified / estimated / unverified / unknown — terpisah dari `status`
    # (status = alur persetujuan admin, data_status = kualitas nilai).
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    wilayah_administratif: Mapped[str | None] = mapped_column(String(120), nullable=True)
    wilayah_operasional: Mapped[str | None] = mapped_column(String(24), nullable=True)
    basis_harga: Mapped[str | None] = mapped_column(String(16), nullable=True)
    eligibility_harga: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="LEGACY")
    # --- 5B.3.23: metadata sumber, normalisasi Decimal, masa berlaku ---
    source_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    original_price: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    original_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    normalized_price: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    normalized_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    verification_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    expires_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    normalization_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    import_key: Mapped[str | None] = mapped_column(String(120), nullable=True, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="1", default=True)
    recorded_date: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)
    source_type: Mapped[PriceSourceType] = mapped_column(
        enum_column(PriceSourceType, "price_source_type"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(150), nullable=False)
    status: Mapped[PriceStatus] = mapped_column(
        enum_column(PriceStatus, "price_status"), nullable=False, server_default="pending"
    )
    # Siapa yang mencatat harga ini. Ditulis server dari token, bukan dari
    # body, supaya antrean verifikasi tahu siapa menyetor.
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Price id={self.id} ingredient_id={self.ingredient_id} price={self.price}>"


class PriceVerification(Base):
    __tablename__ = "price_verifications"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    price_id: Mapped[int] = mapped_column(
        ForeignKey("prices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    admin_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[PriceVerificationStatus] = mapped_column(
        enum_column(PriceVerificationStatus, "price_verification_status"), nullable=False
    )
    note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class PriceHistory(Base):
    """Histori harga — append-only."""

    __tablename__ = "price_history"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    price_id: Mapped[int | None] = mapped_column(
        ForeignKey("prices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    region_id: Mapped[int | None] = mapped_column(
        ForeignKey("regions.id", ondelete="SET NULL"), nullable=True
    )
    price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False, server_default="kg")
    recorded_date: Mapped[date] = mapped_column(Date, nullable=False)
    source: Mapped[str] = mapped_column(String(150), nullable=False)
    source_type: Mapped[PriceSourceType] = mapped_column(
        enum_column(PriceSourceType, "price_history_source_type"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # new / changed / deleted
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    changed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class ScrapedPrice(Base):
    """Harga komoditas hasil scraping SISKAPERBAPO (per tanggal & wilayah).

    Unik per (tanggal, wilayah, komoditas, satuan) supaya scraping berulang
    pada hari yang sama tidak menggandakan baris.
    """

    __tablename__ = "scraped_prices"
    __table_args__ = (
        UniqueConstraint(
            "tanggal", "wilayah", "komoditas", "satuan",
            name="uq_scraped_prices_key",
        ),
        Index("ix_scraped_prices_wilayah_tanggal", "wilayah", "tanggal"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tanggal: Mapped[date] = mapped_column(Date, nullable=False)
    wilayah: Mapped[str] = mapped_column(String(60), nullable=False)
    komoditas: Mapped[str] = mapped_column(String(160), nullable=False)
    satuan: Mapped[str] = mapped_column(String(40), nullable=False)
    harga: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    source: Mapped[str] = mapped_column(
        String(150), nullable=False, server_default="SISKAPERBAPO Jatim"
    )
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # --- Verifikasi admin ---
    status: Mapped[PriceStatus] = mapped_column(
        enum_column(PriceStatus, "scraped_price_status"),
        nullable=False,
        server_default="pending",
        default=PriceStatus.PENDING,
    )
    # Bahan menu tujuan (disarankan otomatis, dapat diubah admin saat verifikasi).
    ingredient_id: Mapped[int | None] = mapped_column(
        ForeignKey("ingredients.id", ondelete="SET NULL"), nullable=True, index=True
    )
    verified_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verification_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Baris `prices` yang dibuat/diperbarui saat disetujui (sumber update engine).
    price_id: Mapped[int | None] = mapped_column(
        ForeignKey("prices.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # --- 5B.3.23: metadata lengkap & normalisasi (additif) ---
    source_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    original_price: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    original_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    normalized_price: Mapped[float | None] = mapped_column(Numeric(14, 4), nullable=True)
    normalized_unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    verification_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    expires_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    normalization_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )


class ScraperRun(Base):
    __tablename__ = "scraper_runs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(150), nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[ScraperStatus] = mapped_column(
        enum_column(ScraperStatus, "scraper_status"), nullable=False, server_default="failed"
    )
    items_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ScraperRun id={self.id} status={self.status.value!r}>"
