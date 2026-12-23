"""Skema Pydantic untuk CRUD data master admin.

Mencakup: bahan pangan (ingredients), nutrisi (nutrition_facts),
menu/resep (recipes + komposisi + gizi), musim (seasonal_availability),
dan komoditas lokal (local_availability).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import (
    IngredientCategory,
    LocalLevel,
    MbgSlot,
    RecipeCategory,
    SeasonalStatus,
)


# --------------------------------------------------------------------------
# Wilayah
# --------------------------------------------------------------------------
class RegionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    province: str


# --------------------------------------------------------------------------
# Bahan pangan
# --------------------------------------------------------------------------
class IngredientBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: IngredientCategory
    unit: str = Field(default="kg", max_length=20)
    description: str | None = None
    is_local: bool = False
    is_in_season: bool = False
    # Slot MBG yang diisi bahan ini. Mesin memakai ini untuk menentukan komponen
    # apa yang sudah terpenuhi oleh satu sajian.
    mbg_slot: MbgSlot | None = None
    # Daftar alergen, mis. ["kedelai"]. Mesin membuang menu yang memuat alergen
    # milik pengguna, jadi daftar ini harus diisi dengan benar.
    allergens: list[str] = Field(default_factory=list, max_length=10)
    # Metadata identitas & kualitas bahan (additif, opsional).
    condition: str | None = Field(default=None, max_length=24)
    identity_status: str | None = Field(default=None, max_length=24)
    density_g_per_ml: float | None = Field(default=None, gt=0)
    data_status: str | None = Field(default=None, max_length=24)
    source_data: str | None = Field(default=None, max_length=200)

    @field_validator("allergens", mode="before")
    @classmethod
    def _empty_allergens(cls, value: object) -> object:
        return [] if value is None else value


class IngredientCreate(IngredientBase):
    pass


class IngredientUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    category: IngredientCategory | None = None
    unit: str | None = Field(default=None, max_length=20)
    description: str | None = None
    is_local: bool | None = None
    is_in_season: bool | None = None
    mbg_slot: MbgSlot | None = None
    allergens: list[str] | None = Field(default=None, max_length=10)
    condition: str | None = Field(default=None, max_length=24)
    identity_status: str | None = Field(default=None, max_length=24)
    density_g_per_ml: float | None = Field(default=None, gt=0)
    data_status: str | None = Field(default=None, max_length=24)
    source_data: str | None = Field(default=None, max_length=200)


class IngredientOut(IngredientBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    used_in_menus: int = 0
    allergen_details: list[dict] = Field(default_factory=list)
    dataset_version: str | None = None
    is_active: bool | None = None
    status_gizi: str | None = None
    status_alergen: str | None = None
    status_harga: str | None = None
    status_lokal: str | None = None
    canonical_decision: str | None = None
    eligibility_master: str | None = None
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------
# Nutrisi bahan
# --------------------------------------------------------------------------
# Gizi yang dihitung mesin rekomendasi. Bedanya dengan `details`: kolom di bawah
# ini mengubah hasil rekomendasi, `details` tidak.


class NutritionFactIn(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # None berarti belum tersedia; 0 berarti benar-benar nol. Jangan digabung.
    calories: float | None = Field(default=None, ge=0)
    protein: float | None = Field(default=None, ge=0)
    carbs: float | None = Field(default=None, ge=0)
    fat: float | None = Field(default=None, ge=0)
    fiber: float | None = Field(default=None, ge=0)
    # Bagian Dapat Dimakan (%). Mesin membagi gram bersih dengan angka ini untuk
    # mendapat berat yang harus dibeli; isi 0 dianggap 100.
    bdd_percent: float | None = Field(default=100, gt=0, le=100)
    calcium_mg: float | None = Field(default=None, ge=0)
    iron_mg: float | None = Field(default=None, ge=0)
    vitamin_a_mcg: float | None = Field(default=None, ge=0)
    vitamin_c_mg: float | None = Field(default=None, ge=0)
    sugar_g: float | None = Field(default=None, ge=0)
    sodium_mg: float | None = Field(default=None, ge=0)
    details: dict = Field(default_factory=dict)
    source: str = Field(default="TKPI Kemenkes RI", max_length=100)
    # Metadata kualitas/provenansi (additif; tidak mengubah field angka lama).
    basis: str | None = Field(default=None, max_length=60)
    condition: str | None = Field(default=None, max_length=24)
    data_status: str | None = Field(default=None, max_length=24)
    estimation_method: str | None = Field(default=None, max_length=200)
    value_status: dict | None = None


class NutritionFactOut(NutritionFactIn):
    model_config = ConfigDict(from_attributes=True)

    ingredient_id: int
    bdd_percent: float | None = None
    bdd_status: str | None = None
    status_kualitas_komposisi: str | None = None
    eligibility_komposisi: str | None = None
    karantina_5b33: bool | None = None
    dataset_version: str | None = None


# --------------------------------------------------------------------------
# Menu / resep
# --------------------------------------------------------------------------
class RecipeIngredientIn(BaseModel):
    ingredient_id: int | None = None
    name: str = Field(min_length=1, max_length=100)
    quantity: float = Field(gt=0)
    unit: str = Field(default="kg", max_length=20)
    estimated_price: float = Field(default=0, ge=0)
    is_pantry: bool = False
    note: str | None = Field(default=None, max_length=100)
    weight_gross_g: float | None = Field(default=None, ge=0)
    weight_net_g: float | None = Field(default=None, ge=0)
    original_unit: str | None = Field(default=None, max_length=20)
    cooking_method: str | None = Field(default=None, max_length=100)
    data_status: str | None = Field(default=None, max_length=24)


class RecipeIngredientOut(RecipeIngredientIn):
    model_config = ConfigDict(from_attributes=True)

    id: int


class RecipeNutritionIn(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    calories: float | None = Field(default=None, ge=0)
    protein: float | None = Field(default=None, ge=0)
    carbohydrates: float | None = Field(default=None, ge=0)
    fat: float | None = Field(default=None, ge=0)
    fiber: float | None = Field(default=None, ge=0)


class RecipeBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: RecipeCategory = RecipeCategory.MAKANAN_UTAMA
    description: str | None = None
    servings: int = Field(default=4, ge=1, le=100)
    cooking_time_min: int = Field(default=30, ge=1, le=600)
    steps: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    image_url: str | None = Field(default=None, max_length=255)
    image_file_id: str | None = Field(default=None, max_length=120)
    image_key: str | None = Field(default=None, max_length=50)
    image_alt: str | None = Field(default=None, max_length=255)
    is_local: bool = False
    in_season: bool = False
    is_vegetarian: bool = False
    estimated_cost: float = Field(default=0, ge=0)
    meal_kind: Literal['hidangan', 'komponen'] = 'komponen'
    net_weight_g: float | None = Field(default=None, ge=0)
    cooked_weight_g: float | None = Field(default=None, ge=0)
    portion_weight_g: float | None = Field(default=None, ge=0)
    cooking_method: str | None = Field(default=None, max_length=100)
    data_status: str | None = Field(default=None, max_length=24)
    source_recipe: str | None = Field(default=None, max_length=200)


class RecipeCreate(RecipeBase):
    ingredients: list[RecipeIngredientIn] = Field(default_factory=list)
    nutrition: RecipeNutritionIn | None = None
    food_safety_ids: list[int] = Field(default_factory=list)


class RecipeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    category: RecipeCategory | None = None
    description: str | None = None
    servings: int | None = Field(default=None, ge=1, le=100)
    cooking_time_min: int | None = Field(default=None, ge=1, le=600)
    steps: list[str] | None = None
    tags: list[str] | None = None
    image_url: str | None = Field(default=None, max_length=255)
    image_file_id: str | None = Field(default=None, max_length=120)
    image_key: str | None = Field(default=None, max_length=50)
    image_alt: str | None = Field(default=None, max_length=255)
    is_local: bool | None = None
    in_season: bool | None = None
    is_vegetarian: bool | None = None
    estimated_cost: float | None = Field(default=None, ge=0)
    meal_kind: Literal['hidangan', 'komponen'] | None = None
    net_weight_g: float | None = Field(default=None, ge=0)
    cooked_weight_g: float | None = Field(default=None, ge=0)
    portion_weight_g: float | None = Field(default=None, ge=0)
    cooking_method: str | None = Field(default=None, max_length=100)
    data_status: str | None = Field(default=None, max_length=24)
    source_recipe: str | None = Field(default=None, max_length=200)
    ingredients: list[RecipeIngredientIn] | None = None
    nutrition: RecipeNutritionIn | None = None
    food_safety_ids: list[int] | None = None


class RecipeFoodSafetyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    topic: str
    verification: str


class RecipeOut(RecipeBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nutrition: RecipeNutritionIn | None = None
    ingredients: list[RecipeIngredientOut] = Field(default_factory=list)
    food_safety: list[RecipeFoodSafetyOut] = Field(default_factory=list)
    price_updated_at: datetime | None = None
    # Metadata kualitas/provenansi aditif dari snapshot/resep.
    nutrition_quality: dict = Field(default_factory=dict)
    allergen_quality: dict = Field(default_factory=dict)
    availability_meta: dict = Field(default_factory=dict)
    source_meta: dict = Field(default_factory=dict)
    ingredient_quality: list[dict] = Field(default_factory=list)
    cost_transparency: dict | None = None
    warung_prices: list[dict] = Field(default_factory=list)
    # Metadata dataset final (aditif; null untuk data legacy tanpa status final).
    eligibility_resep: str | None = None
    eligibility_reason: str | None = None
    status_kualitas_resep_final: str | None = None
    direct_serving_category: str | None = None
    basis_porsi_status: str | None = None
    yield_status: str | None = None
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------------------------------
# Musim
# --------------------------------------------------------------------------
class SeasonalBase(BaseModel):
    ingredient_id: int
    month: int = Field(ge=1, le=12)
    status: SeasonalStatus = SeasonalStatus.IN_SEASON
    source: str | None = Field(default=None, max_length=150)
    data_status: str | None = Field(default=None, max_length=24)


class SeasonalCreate(SeasonalBase):
    pass


class SeasonalUpdate(BaseModel):
    ingredient_id: int | None = None
    month: int | None = Field(default=None, ge=1, le=12)
    status: SeasonalStatus | None = None
    source: str | None = Field(default=None, max_length=150)
    data_status: str | None = Field(default=None, max_length=24)


class SeasonalRangeIn(BaseModel):
    """Rentang bulan panen satu bahan.

    Satu permintaan mengganti seluruh baris bulan bahan ini, jadi admin tidak
    perlu mengirim dua belas baris. Rentang boleh memotong tahun
    (November s/d Februari).
    """

    start_month: int = Field(ge=1, le=12)
    end_month: int = Field(ge=1, le=12)
    status: SeasonalStatus = SeasonalStatus.IN_SEASON

    @property
    def bulan(self) -> list[int]:
        if self.start_month <= self.end_month:
            return list(range(self.start_month, self.end_month + 1))
        return list(range(self.start_month, 13)) + list(range(1, self.end_month + 1))


class SeasonalOut(SeasonalBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    dataset_version: str | None = None


# --------------------------------------------------------------------------
# Komoditas lokal
# --------------------------------------------------------------------------
class LocalBase(BaseModel):
    ingredient_id: int
    region_id: int
    level: LocalLevel = LocalLevel.AVAILABLE
    source: str | None = Field(default=None, max_length=150)
    data_status: str | None = Field(default=None, max_length=24)


class LocalCreate(LocalBase):
    pass


class LocalUpdate(BaseModel):
    ingredient_id: int | None = None
    region_id: int | None = None
    level: LocalLevel | None = None
    source: str | None = Field(default=None, max_length=150)
    data_status: str | None = Field(default=None, max_length=24)


class LocalOut(LocalBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_observation_id: str | None = None
    wilayah_operasional: str | None = None
    status_kualitas: str | None = None
    id_bahan_kandidat: str | None = None


# --------------------------------------------------------------------------
# Tabel gabungan bahan + gizi + harga untuk dasbor admin
# --------------------------------------------------------------------------
class NutritionGridRow(BaseModel):
    """Satu baris tabel admin: bahan, gizinya, harga, dan pemakaian di menu."""

    ingredient_id: int
    code: str | None = None
    name: str
    category: str
    unit: str
    mbg_slot: str | None = None
    allergens: list[str] = Field(default_factory=list)
    is_local: bool = False
    used_in_menus: int = 0
    price_per_kg: float | None = None
    price_source: str | None = None
    price_status: str | None = None
    condition: str | None = None
    identity_status: str | None = None
    density_g_per_ml: float | None = None
    data_status: str | None = None
    source_data: str | None = None
    allergen_details: list[dict] = Field(default_factory=list)
    nutrition: NutritionFactIn | None = None


class NutritionGridUpdate(BaseModel):
    """Simpan satu baris: identitas bahan, gizi, dan harga sekaligus."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    category: IngredientCategory | None = None
    unit: str | None = Field(default=None, max_length=20)
    mbg_slot: MbgSlot | None = None
    allergens: list[str] | None = Field(default=None, max_length=10)
    nutrition: NutritionFactIn | None = None
    price_per_kg: float | None = Field(default=None, gt=0, le=10_000_000)
