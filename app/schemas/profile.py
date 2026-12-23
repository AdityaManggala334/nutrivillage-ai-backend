"""Skema Pydantic untuk profil keluarga (FR-02)."""

from __future__ import annotations

import math
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import ActivityLevel, AgeGroup, Gender


class FamilyMemberIn(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    age: int = Field(ge=1, le=120)
    age_group: AgeGroup | None = None
    gender: Gender | None = None
    weight_kg: float = Field(gt=0, le=250)
    height_cm: float | None = Field(default=None, ge=50, le=250)
    activity_level: ActivityLevel = ActivityLevel.SEDANG
    allergies: list[str] = Field(default_factory=list)


class FamilyMemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str | None = None
    age: int
    age_group: AgeGroup | None = None
    gender: Gender | None = None
    weight_kg: float
    height_cm: float | None = None
    activity_level: ActivityLevel
    allergies: list[str] = Field(default_factory=list)


class FamilyProfileIn(BaseModel):
    daily_budget: float = Field(gt=0)
    region: str = Field(min_length=1, max_length=100)
    preferences: list[str] = Field(default_factory=list)
    avoided_ingredients: list[str] = Field(default_factory=list)
    meals_per_day: int = Field(default=3, ge=1, le=5)
    include_susu: bool = True
    onboarded: bool = True
    members: list[FamilyMemberIn] = Field(min_length=1)

    @field_validator('daily_budget', mode='before')
    @classmethod
    def _cek_daily_budget(cls, nilai) -> float:
        if isinstance(nilai, bool):
            raise ValueError('daily_budget harus bilangan rupiah bulat, bukan boolean.')
        if nilai is None:
            raise ValueError('daily_budget wajib diisi.')
        try:
            angka = float(nilai.strip() if isinstance(nilai, str) else nilai)
        except (TypeError, ValueError):
            raise ValueError('daily_budget harus berupa angka.')
        if not math.isfinite(angka):
            raise ValueError('daily_budget harus hingga (bukan NaN/infinity).')
        if angka <= 0:
            raise ValueError('daily_budget harus lebih besar dari 0.')
        if angka != int(angka):
            raise ValueError('daily_budget harus bilangan rupiah bulat; '
                             'nilai pecahan tidak dibulatkan.')
        return angka


class FamilyProfileOut(BaseModel):
    user_id: int
    daily_budget: float
    region: str
    preferences: list[str]
    avoided_ingredients: list[str]
    meals_per_day: int = 3
    include_susu: bool = True
    onboarded: bool
    family_count: int
    members: list[FamilyMemberOut]
    updated_at: datetime


class PlanTargetsOut(BaseModel):
    """Target gizi harian dari profil tersimpan, untuk rekap Meal Planner."""

    daily_energy: float
    daily_protein: float
    daily_budget: float
