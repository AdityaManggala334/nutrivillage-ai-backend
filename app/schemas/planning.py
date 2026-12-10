"""Skema Pydantic meal planner & daftar belanja (FR-15–FR-17, FR-26–FR-29).

Mengacu SKPL V4 Final: Tabel 6.18 (`shopping_lists`), 6.19
(`shopping_list_items`), dan 6.24 (`meal_plans`). Nama field mengikuti
konvensi API (snake_case) lalu dipetakan ke model frontend di Next.js.
"""

from __future__ import annotations

from datetime import datetime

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


class MealPlanCopyIn(BaseModel):
    """Salin semua menu satu hari ke hari lain dalam pekan yang sama."""

    week_id: str = Field(default="pekan-ini", min_length=1, max_length=50)
    from_day: DayOfWeek
    to_day: DayOfWeek
    school_id: int | None = Field(default=None, gt=0)
    group_id: int | None = Field(default=None, gt=0)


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


class ShoppingItemOut(BaseModel):
    id: int
    name: str
    quantity: float
    unit: str
    estimated_price: float
    checked: bool


class ShoppingListOut(BaseModel):
    id: int
    title: str
    note: str
    total_estimated_cost: float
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


class ShoppingPatchIn(BaseModel):
    """Centang bahan (`item_id` + `checked`) atau ubah catatan (`note`)."""

    item_id: int | None = None
    checked: bool | None = None
    note: str | None = Field(default=None, max_length=1000)


class ShoppingItemManualIn(BaseModel):
    """FR-06: tambah bahan secara manual (di luar jadwal & resep)."""

    name: str = Field(min_length=2, max_length=100)
    quantity: float = Field(default=1, gt=0, le=100000)
    unit: str = Field(default="kg", min_length=1, max_length=20)
    estimated_price: float = Field(default=0, ge=0, le=100_000_000)
