"""Model additive untuk integrasi DatasetV2 FINAL (Stage 5B.3.14)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class IngredientIdMap(Base):
    __tablename__ = "ingredient_id_map"
    __table_args__ = (
        UniqueConstraint("legacy_code", name="uq_ingredient_map_legacy_code"),
        UniqueConstraint("canonical_id", name="uq_ingredient_map_canonical_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    legacy_code: Mapped[str] = mapped_column(String(64), nullable=False)
    legacy_ingredient_id: Mapped[int | None] = mapped_column(ForeignKey("ingredients.id", ondelete="SET NULL"), nullable=True)
    canonical_id: Mapped[str] = mapped_column(String(16), nullable=False)
    final_ingredient_id: Mapped[int | None] = mapped_column(ForeignKey("ingredients.id", ondelete="SET NULL"), nullable=True)
    mapping_method: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    mapping_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="verified_exact")


class RecipeIdMap(Base):
    __tablename__ = "recipe_id_map"
    __table_args__ = (
        UniqueConstraint("id_hidangan", name="uq_recipe_map_id_hidangan"),
        UniqueConstraint("final_recipe_id", name="uq_recipe_map_final_recipe_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    final_recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False)
    id_hidangan: Mapped[str] = mapped_column(String(8), nullable=False)
    id_resep: Mapped[str] = mapped_column(String(16), nullable=False)
    legacy_recipe_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    legacy_recipe_id: Mapped[int | None] = mapped_column(ForeignKey("recipes.id", ondelete="SET NULL"), nullable=True)
    mapping_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="new_final_dataset")
    evidence: Mapped[str | None] = mapped_column(String(255), nullable=True)


class FinalIngredientAttributes(Base):
    __tablename__ = "final_ingredient_attributes"
    __table_args__ = (UniqueConstraint("ingredient_id", name="uq_final_ingredient_attributes"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False)
    nama_bahan_asli: Mapped[str | None] = mapped_column(String(160), nullable=True)
    kelompok_bahan: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subkelompok: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nama_latin_kandidat: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status_nama_latin_kandidat: Mapped[str | None] = mapped_column(String(24), nullable=True)
    kondisi_bahan_kandidat: Mapped[str | None] = mapped_column(String(24), nullable=True)
    status_kondisi_kandidat: Mapped[str | None] = mapped_column(String(24), nullable=True)
    status_satuan: Mapped[str | None] = mapped_column(String(32), nullable=True)
    canonical_decision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status_gizi: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status_alergen: Mapped[str | None] = mapped_column(String(24), nullable=True)
    status_harga: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status_lokal: Mapped[str | None] = mapped_column(String(32), nullable=True)
    eligibility_master: Mapped[str | None] = mapped_column(String(32), nullable=True)
    catatan_kualitas: Mapped[str | None] = mapped_column(Text, nullable=True)


class NutritionAttributeStatus(Base):
    __tablename__ = "nutrition_attribute_status"
    __table_args__ = (UniqueConstraint("ingredient_id", "nutrien", name="uq_nutrition_attr_ingredient_nutrient"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, index=True)
    nutrien: Mapped[str] = mapped_column(String(32), nullable=False)
    nilai: Mapped[float | None] = mapped_column(Numeric(12, 4), nullable=True)
    sel_kosong: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    status_kualitas: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status_padanan: Mapped[str | None] = mapped_column(String(24), nullable=True)
    status_sumber: Mapped[str | None] = mapped_column(String(64), nullable=True)
    basis_nilai_gizi: Mapped[str | None] = mapped_column(String(80), nullable=True)
    karantina_5b33: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    eligibility_atribut: Mapped[str] = mapped_column(String(32), nullable=False)
    alasan: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="FINAL_5B311")


class AllergenFinalEvidence(Base):
    __tablename__ = "allergen_final_evidence"
    __table_args__ = (UniqueConstraint("ingredient_id", "component_name", "component_status", name="uq_allergen_final_component"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ingredient_id: Mapped[int] = mapped_column(ForeignKey("ingredients.id", ondelete="CASCADE"), nullable=False, index=True)
    component_name: Mapped[str] = mapped_column(String(120), nullable=False)
    component_status: Mapped[str] = mapped_column(String(32), nullable=False)
    quality_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status_verifikasi: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cross_contact_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="UNKNOWN")
    not_guaranteed_free: Mapped[str] = mapped_column(String(4), nullable=False, server_default="ya")
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    catatan: Mapped[str | None] = mapped_column(Text, nullable=True)
    possible_allergens: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="FINAL_5B311")


class SeasonalEvidence(Base):
    __tablename__ = "seasonal_evidence"
    __table_args__ = (UniqueConstraint("ingredient_id", "evidence_id", name="uq_seasonal_evidence_ingredient_evidence"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    evidence_id: Mapped[str] = mapped_column(String(32), nullable=False)
    ingredient_id: Mapped[int | None] = mapped_column(ForeignKey("ingredients.id", ondelete="SET NULL"), nullable=True, index=True)
    nama_bahan: Mapped[str | None] = mapped_column(String(120), nullable=True)
    wilayah_operasional: Mapped[str | None] = mapped_column(String(24), nullable=True)
    status_bukti_musiman: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tingkat_kepastian: Mapped[str | None] = mapped_column(String(40), nullable=True)
    komoditas_sumber: Mapped[str | None] = mapped_column(String(120), nullable=True)
    periode: Mapped[str | None] = mapped_column(String(120), nullable=True)
    jenis_bukti: Mapped[str | None] = mapped_column(String(160), nullable=True)
    sumber_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    bukti: Mapped[str | None] = mapped_column(Text, nullable=True)
    keterbatasan: Mapped[str | None] = mapped_column(Text, nullable=True)
    eligibility_musiman: Mapped[str | None] = mapped_column(String(24), nullable=True)
    catatan_final: Mapped[str | None] = mapped_column(Text, nullable=True)


class DatasetImportBatch(Base):
    __tablename__ = "dataset_import_batches"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    batch_uuid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    dataset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    checksum_manifest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    row_counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.current_timestamp())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
