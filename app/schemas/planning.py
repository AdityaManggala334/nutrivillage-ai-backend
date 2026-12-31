"""Skema Pydantic meal planner & daftar belanja (FR-15–FR-17, FR-26–FR-29).

Mengacu SKPL V4 Final: Tabel 6.18 (`shopping_lists`), 6.19
(`shopping_list_items`), dan 6.24 (`meal_plans`). Nama field mengikuti
konvensi API (snake_case) lalu dipetakan ke model frontend di Next.js.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import DayOfWeek, MealType, MbgSlot
from app.schemas.master import RecipeOut


class MealPlanIn(BaseModel):
    """Assign / ganti menu pada satu slot jadwal (upsert per hari+waktu).

    Untuk paket MBG SPPG, isi `school_id`, `group_id`, dan `mbg_slot`: satu baris
    = satu komponen paket pada satu hari. Tanpa ketiganya, baris dianggap milik
    jadwal keluarga.
    """

    week_id: str = Field(default="pekan-ini", min_length=1, max_length=50)
    day: DayOfWeek
    slot: MealType
    recipe_id: int = Field(gt=0)
    note: str = Field(default="", max_length=255)
    school_id: int | None = Field(default=None, gt=0)
    group_id: int | None = Field(default=None, gt=0)
    mbg_slot: MbgSlot | None = None
    # Paket keluarga: tambah hidangan ke slot yang sudah terisi, atau ganti
    # satu baris hidangan tanpa menghapus hidangan lain di slot yang sama.
    append: bool = False
    replace_entry_id: int | None = Field(default=None, gt=0)
    csrf_token: str | None = Field(default=None, max_length=200)


class MealPlanCopyIn(BaseModel):
    """Salin semua menu satu hari ke hari lain dalam pekan yang sama."""

    week_id: str = Field(default="pekan-ini", min_length=1, max_length=50)
    from_day: DayOfWeek
    to_day: DayOfWeek
    school_id: int | None = Field(default=None, gt=0)
    group_id: int | None = Field(default=None, gt=0)
    csrf_token: str | None = Field(default=None, max_length=200)


class MealPlanOut(BaseModel):
    id: int
    week_id: str
    day: DayOfWeek
    slot: MealType
    note: str
    recipe: RecipeOut | None = None
    school_id: int | None = None
    group_id: int | None = None
    mbg_slot: MbgSlot | None = None


class MealPlanRemovedOut(BaseModel):
    entry_id: int


class GenerateMealPlanIn(BaseModel):
    """Minta pratinjau/terapkan rencana pekan otomatis (keluarga atau SPPG)."""

    week_id: str = Field(default="pekan-ini", min_length=1, max_length=50)
    scope: Literal["keluarga", "sppg"] = "keluarga"
    goal: Literal["hemat", "seimbang", "tinggi-protein", "rendah-lemak", "pangan-lokal"] = "seimbang"
    school_id: int | None = Field(default=None, gt=0)
    group_id: int | None = Field(default=None, gt=0)
    budget_per_portion: float | None = Field(default=None, gt=0)
    mode: Literal["replace", "fill_empty"] = "replace"
    csrf_token: str | None = Field(default=None, max_length=200)


class GeneratedMealItem(BaseModel):
    recipe_id: int
    slot: MealType
    component: MbgSlot | None = None


class GeneratedMealDay(BaseModel):
    day: DayOfWeek
    items: list[GeneratedMealItem] = Field(default_factory=list)
    cost_per_day: float = 0
    cost_per_portion: float | None = None


class WeeklyMealPlanOut(BaseModel):
    status: Literal["ok", "infeasible"]
    week_id: str
    scope: Literal["keluarga", "sppg"]
    goal: str | None = None
    days: list[GeneratedMealDay] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    reason: str | None = None
    suggestion: str | None = None
    minimum_budget: float | None = None
    total_cost: float = 0
    daily_budget: float | None = None
    budget_per_portion: float | None = None


class MealPlanApplyOut(BaseModel):
    saved: int


class ShoppingItemOut(BaseModel):
    id: int
    name: str
    quantity: float
    unit: str
    estimated_price: float
    # False = harga belum tersedia (estimated_price 0 bukan berarti gratis).
    price_available: bool = False
    checked: bool


class ShoppingListOut(BaseModel):
    id: int
    title: str
    note: str
    total_estimated_cost: float
    total_checked_cost: float = 0
    total_remaining_cost: float = 0
    unpriced_count: int = 0
    generated_at: datetime
    items: list[ShoppingItemOut] = Field(default_factory=list)


class ShoppingGenerateIn(BaseModel):
    """Buat ulang dari jadwal (`week_id`) ATAU gabung satu resep (`recipe_id`).

    `school_id`/`group_id` memilih paket MBG satu kelompok; tanpa keduanya
    dipakai jadwal keluarga.
    """

    week_id: str | None = Field(default=None, max_length=50)
    recipe_id: int | None = None
    school_id: int | None = Field(default=None, gt=0)
    group_id: int | None = Field(default=None, gt=0)
    csrf_token: str | None = Field(default=None, max_length=200)


class ShoppingPatchIn(BaseModel):
    """Centang bahan (`item_id` + `checked`) atau ubah catatan (`note`)."""

    item_id: int | None = None
    checked: bool | None = None
    note: str | None = Field(default=None, max_length=1000)
    csrf_token: str | None = Field(default=None, max_length=200)


class ShoppingItemManualIn(BaseModel):
    """FR-06: tambah bahan secara manual (di luar jadwal & resep)."""

    name: str = Field(min_length=2, max_length=100)
    quantity: float = Field(default=1, gt=0, le=100000)
    unit: str = Field(default="kg", min_length=1, max_length=20)
    estimated_price: float = Field(default=0, ge=0, le=100_000_000)
    csrf_token: str | None = Field(default=None, max_length=200)
