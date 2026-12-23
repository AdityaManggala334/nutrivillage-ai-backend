"""Model wilayah, bahan pangan, gizi, dan ketersediaan.

Mengacu SKPL V4 Final Tabel 6.6 (regions), 6.7 (ingredients),
6.8 (nutrition_facts), 6.14 (seasonal_availability), 6.15 (local_availability).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    JSON,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.enums import IngredientCategory, LocalLevel, SeasonalStatus, MbgSlot, enum_column

if TYPE_CHECKING:
    from app.models.recipe import RecipeIngredient


class Region(Base):
    __tablename__ = "regions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    province: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default="Jawa Timur"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Region id={self.id} name={self.name!r}>"


class Ingredient(Base):
    __tablename__ = "ingredients"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # Kode asli dari frontend (mis. "bahan-beras") untuk pencocokan seed.
    code: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[IngredientCategory] = mapped_column(
        enum_column(IngredientCategory, "ingredient_category"), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(20), nullable=False, server_default="kg")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Ekstensi website: penanda pangan lokal & musim (dipakai admin & Explore).
    is_local: Mapped[bool] = mapped_column(nullable=False, server_default="0")
    is_in_season: Mapped[bool] = mapped_column(nullable=False, server_default="0")
    # Slot MBG yang diisi bahan ini (lauk hewani vs nabati tidak dibedakan oleh
    # `category`, jadi disimpan eksplisit dan dapat diubah admin).
    mbg_slot: Mapped[MbgSlot | None] = mapped_column(
        enum_column(MbgSlot, "mbg_slot"), nullable=True
    )
    # Daftar alergen (mis. ["kedelai"], ["susu"]). Engine membuang menu bila
    # penguna punya alergi yang cocok; admin yang merawatnya.
    allergens: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # --- Atribut identitas Dataset V2 (kolom String, lihat app.models.enums) ---
    # Kondisi bahan saat nilai gizinya diukur: segar/mentah/kering/matang/...
    condition: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # jelas / ambigu / belum_diketahui. 'ambigu' menandai identitas yang perlu
    # ditinjau; bukan alasan menghapus bahan.
    identity_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # Densitas hanya diisi bila diukur/diketahui; NULL berarti tidak boleh
    # mengonversi massa<->volume untuk bahan ini.
    density_g_per_ml: Mapped[float | None] = mapped_column(Numeric(6, 3), nullable=True)
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source_data: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="LEGACY")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    nutrition: Mapped["NutritionFact | None"] = relationship(
        back_populates="ingredient", uselist=False, cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Ingredient id={self.id} name={self.name!r}>"


class NutritionFact(Base):
    """Kandungan gizi per 100 g bahan (master TKPI Kemenkes RI)."""

    __tablename__ = "nutrition_facts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    # Zat gizi per 100 g. NULL berarti BELUM TERSEDIA (bukan nol). Engine
    # membedakan keduanya: menu dengan makro NULL tidak boleh dinilai seolah
    # 0 kkal, dan mikro NULL tidak dihitung sebagai kekurangan.
    calories: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    protein: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    carbs: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    fat: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    fiber: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    # Bagian Dapat Dimakan (%). Biaya = (gram bersih / BDD) x harga per kg kotor.
    bdd_percent: Mapped[float | None] = mapped_column(
        Numeric(5, 1), nullable=True
    )
    # Mikronutrien per 100 g. NULL = belum tersedia di sumber.
    calcium_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    iron_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    vitamin_a_mcg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    vitamin_c_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    sugar_g: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    sodium_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    # --- Konteks nilai gizi (Dataset V2) ---
    # Basis angka: mis. "100 g bagian dapat dimakan".
    basis: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Kondisi bahan saat dianalisis; harus cocok dengan recipes/ingredients.
    condition: Mapped[str | None] = mapped_column(String(24), nullable=True)
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    bdd_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    status_kualitas_komposisi: Mapped[str | None] = mapped_column(String(16), nullable=True)
    eligibility_komposisi: Mapped[str | None] = mapped_column(String(32), nullable=True)
    karantina_5b33: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    dataset_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="LEGACY")
    # Hanya diisi bila nilai adalah estimasi; NULL bila terukur/tersumber.
    estimation_method: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Status per nilai. NULL = status per nilai belum diisi (bukan warisan
    # `data_status`). Isi JSON divalidasi app.services.nutrition_status
    # (database tidak bisa CHECK JSON).
    value_status: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Gizi TKPI lainnya (lemak jenuh, omega, vitamin D/E/K/B, mineral tambahan).
    # Disimpan sebagai JSON karena tidak dibaca mesin — hanya untuk kelengkapan
    # data dan penelusuran sumber.
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default="TKPI Kemenkes RI"
    )

    ingredient: Mapped["Ingredient"] = relationship(back_populates="nutrition")


class NutritionVariant(Base):
    """Komposisi gizi untuk kondisi lain dari bahan yang sama.

    `nutrition_facts` tetap catatan DEFAULT yang dibaca mesin. Tabel ini tidak
    pernah menimpa default; ia menyimpan versi mati/kering/goreng dan
    membiarkan sumber berbeda (TKPI vs USDA) hidup berdampingan.

    Identitas baris adalah ``identity_key`` = hash(ingredient, variant_key,
    source_ref, basis), bukan sekadar (ingredient, variant_key). Karena itu
    sumber berbeda tidak saling menolak.
    """

    __tablename__ = "nutrition_variants"
    __table_args__ = (
        UniqueConstraint("identity_key", name="uq_nutrition_variant"),
        Index("ix_nutrition_variant_ingredient", "ingredient_id"),
        Index("ix_nutrition_variant_status", "data_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False
    )
    # Kosakata tertutup: raw/boiled/steamed/fried/deep_fried/dried/roasted/
    # grilled/fermented/processed.
    variant_key: Mapped[str] = mapped_column(String(32), nullable=False)
    # Teks asli dari sumber, untuk penelusuran; tidak dipakai sebagai kunci.
    condition_source: Mapped[str | None] = mapped_column(String(60), nullable=True)
    basis: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Penanda sumber yang ringkas dan stabil (mis. "TKPI-2019", "USDA-FDC").
    source_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Bila kelak mesin butuh satu nilai: skor ini menang sebelum urutan id.
    source_priority: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    data_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="unverified"
    )
    value_status: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    calories: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    protein: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    carbs: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    fat: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    fiber: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    sugar_g: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    sodium_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    calcium_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    iron_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    vitamin_a_mcg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    vitamin_c_mg: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    # BDD untuk bentuk ini; NULL bila tidak bersumber (jangan diisi 100).
    bdd_percent: Mapped[float | None] = mapped_column(Numeric(5, 1), nullable=True)
    estimation_method: Mapped[str | None] = mapped_column(String(200), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    identity_key: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class IngredientAllergen(Base):
    """Satu baris = satu alergen untuk satu bahan, beserta statusnya.

    `ingredients.allergens` tetap dipakai mesin sebagai daftar token cepat;
    tabel ini menyimpan status per alergen sehingga "belum diketahui" tidak
    pernah tampil sebagai "bebas alergen".
    """

    __tablename__ = "ingredient_allergens"
    __table_args__ = (
        UniqueConstraint("ingredient_id", "token", name="uq_ingredient_allergen"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token: Mapped[str] = mapped_column(String(40), nullable=False)
    # kandidat / belum_diketahui / terverifikasi (lihat AllergenStatus).
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    # belum_diketahui / rendah / sedang / tinggi; NULL = belum dinilai.
    cross_contamination_risk: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)


class SeasonalAvailability(Base):
    __tablename__ = "seasonal_availability"
    __table_args__ = (UniqueConstraint("ingredient_id", "month", name="uq_seasonal_ingredient_month"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    month: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[SeasonalStatus] = mapped_column(
        enum_column(SeasonalStatus, "seasonal_status"),
        nullable=False,
        server_default="in_season",
    )
    # Kualitas data musim terpisah dari kondisinya (off_season != not_available).
    source: Mapped[str | None] = mapped_column(String(150), nullable=True)
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)


class LocalAvailability(Base):
    __tablename__ = "local_availability"
    __table_args__ = (UniqueConstraint("ingredient_id", "region_id", name="uq_local_ingredient_region"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, index=True
    )
    region_id: Mapped[int] = mapped_column(
        ForeignKey("regions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    level: Mapped[LocalLevel] = mapped_column(
        enum_column(LocalLevel, "local_level"), nullable=False, server_default="available"
    )
    source: Mapped[str | None] = mapped_column(String(150), nullable=True)
    # Kualitas data ketersediaan terpisah dari level ketersediaannya.
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)


class LocalProductionRecord(Base):
    """Observasi produksi tahunan atau bulanan dari sumber resmi.

    Terpisah dari `seasonal_availability` (pola musim) dan `local_availability`
    (ketersediaan aktual) karena ketiganya menjawab pertanyaan berbeda.

    ``ingredient_id`` boleh NULL: data produksi sering diterbitkan per komoditas
    dan belum tentu dapat dipetakan ke bahan katalog. Mapping tidak pernah
    ditebak berdasarkan kemiripan nama.
    """

    __tablename__ = "local_production_records"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_local_production_dedupe"),
        Index("ix_local_production_ingredient", "ingredient_id"),
        Index("ix_local_production_wilayah", "region_id", "period_year"),
        Index("ix_local_production_jenis", "data_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int | None] = mapped_column(
        ForeignKey("ingredients.id", ondelete="SET NULL"), nullable=True
    )
    commodity_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # mapped / unmapped / ambiguous.
    mapping_status: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="unmapped"
    )
    region_id: Mapped[int | None] = mapped_column(
        ForeignKey("regions.id", ondelete="SET NULL"), nullable=True
    )
    region_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    period_year: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL untuk data tahunan; wajib 1-12 untuk data bulanan.
    period_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # annual_production / periodic_production.
    data_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_institution: Mapped[str | None] = mapped_column(String(150), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_document_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    data_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="unverified"
    )
    # Wajib bila data_status='estimated'; NULL bila bukan estimasi.
    estimation_method: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(32), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    wilayah_operasional: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source_observation_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    id_bahan_kandidat: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status_kualitas: Mapped[str | None] = mapped_column(String(16), nullable=True)
    catatan_final: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class LocalProductionHistory(Base):
    """Jejak perubahan observasi produksi — append-only.

    Tanpa ini, koreksi nilai menghapus angka lama tanpa bukti. Ditulis oleh
    lapisan aplikasi (importer/admin) dalam transaksi yang sama.
    """

    __tablename__ = "local_production_history"
    __table_args__ = (
        Index("ix_local_production_history_record", "record_id"),
        Index("ix_local_production_history_key", "dedupe_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    record_id: Mapped[int | None] = mapped_column(
        ForeignKey("local_production_records.id", ondelete="SET NULL"), nullable=True
    )
    dedupe_key: Mapped[str] = mapped_column(String(32), nullable=False)
    # Salinan identitas observasi. Tanpa ini, riwayat menjadi hash yang tidak
    # terbaca setelah record utama dihapus.
    commodity_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    region_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    period_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    period_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # create / update / delete
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    old_value: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    new_value: Mapped[float | None] = mapped_column(Numeric(14, 3), nullable=True)
    old_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    new_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    changed_fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # importer / admin / koreksi_manual
    change_source: Mapped[str | None] = mapped_column(String(40), nullable=True)
    changed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
