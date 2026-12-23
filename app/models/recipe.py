"""Model resep/menu, gizi per resep, dan komposisi bahan.

Mengacu SKPL V4 Final Tabel 6.12 (recipes), 6.13 (recipe_ingredients),
plus ekstensi website: `recipe_nutrition`, biaya, tag, dan atribut tampilan.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.enums import RecipeCategory, enum_column

if TYPE_CHECKING:
    from app.models.catalog import Ingredient
    from app.models.content import FoodSafetyInfo


# Relasi eksplisit menu -> catatan keamanan pangan (bukan tebakan nama bahan).
recipe_food_safety = Table(
    "recipe_food_safety",
    Base.metadata,
    Column("recipe_id", ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "food_safety_id",
        ForeignKey("food_safety_info.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Recipe(Base):
    __tablename__ = "recipes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # Kode asli frontend (mis. "resep-nasi-pecel") untuk pencocokan seed.
    code: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[RecipeCategory] = mapped_column(
        enum_column(RecipeCategory, "recipe_category"),
        nullable=False,
        server_default="Makanan Utama",
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    servings: Mapped[int] = mapped_column(Integer, nullable=False, server_default="4")
    cooking_time_min: Mapped[int] = mapped_column(Integer, nullable=False, server_default="30")
    image_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    image_file_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    steps: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_vegetarian: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="0"
    )
    # --- Ekstensi website ---
    estimated_cost: Mapped[float] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0"
    )
    tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    image_key: Mapped[str | None] = mapped_column(String(50), nullable=True)
    image_alt: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_local: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    in_season: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    # 'hidangan' = paket lengkap (nasi pecel, soto); 'komponen' = satu slot MBG
    # (nasi putih, tempe bacem, pisang). Slot yang dipenuhi hidangan SELALU
    # diturunkan dari kategori mbg_slot bahannya, tidak ditulis di sini.
    meal_kind: Mapped[str] = mapped_column(
        String(12), nullable=False, server_default="komponen"
    )
    # --- Berat & pengolahan (Dataset V2). NULL = belum diukur, bukan nol. ---
    # Jangan menyamakan berat bahan mentah dengan berat hasil masak.
    net_weight_g: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    cooked_weight_g: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    portion_weight_g: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    cooking_method: Mapped[str | None] = mapped_column(String(100), nullable=True)
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    source_recipe: Mapped[str | None] = mapped_column(String(200), nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="LEGACY")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    status_kualitas_resep_final: Mapped[str | None] = mapped_column(String(32), nullable=True)
    eligibility_resep: Mapped[str | None] = mapped_column(String(32), nullable=True)
    basis_porsi_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    yield_status: Mapped[str | None] = mapped_column(String(80), nullable=True)
    direct_serving_category: Mapped[str | None] = mapped_column(String(48), nullable=True)
    source_recipe_final: Mapped[str | None] = mapped_column(String(255), nullable=True)
    catatan_final: Mapped[str | None] = mapped_column(Text, nullable=True)
    price_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    nutrition: Mapped["RecipeNutrition | None"] = relationship(
        back_populates="recipe", uselist=False, cascade="all, delete-orphan"
    )
    ingredients: Mapped[list["RecipeIngredient"]] = relationship(
        back_populates="recipe", cascade="all, delete-orphan", lazy="selectin"
    )
    food_safety: Mapped[list["FoodSafetyInfo"]] = relationship(
        secondary=recipe_food_safety, lazy="selectin"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Recipe id={self.id} name={self.name!r}>"


class RecipeNutrition(Base):
    """Kandungan gizi per resep (ekstensi website)."""

    __tablename__ = "recipe_nutrition"

    recipe_id: Mapped[int] = mapped_column(
        ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True
    )
    # NULL = gizi menu tidak dapat dihitung (bahan tanpa data), bukan nol.
    calories: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    protein: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    carbohydrates: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    fat: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)
    fiber: Mapped[float | None] = mapped_column(Numeric(8, 1), nullable=True)

    recipe: Mapped["Recipe"] = relationship(back_populates="nutrition")


class RecipeIngredient(Base):
    __tablename__ = "recipe_ingredients"
    __table_args__ = (
        UniqueConstraint("recipe_id", "ingredient_id", name="uq_recipe_ingredient"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    recipe_id: Mapped[int] = mapped_column(
        ForeignKey("recipes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ingredient_id: Mapped[int | None] = mapped_column(
        ForeignKey("ingredients.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Nama bahan disimpan juga agar tetap terbaca bila ingredient_id NULL.
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(10, 3), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False, server_default="kg")
    estimated_price: Mapped[float] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0"
    )
    is_pantry: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    note: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # --- Berat & satuan asli (Dataset V2) ---
    # `quantity` adalah takaran yang dipakai; berat net/gross dicatat terpisah
    # supaya BDD tidak dihitung dua kali dan ml tidak diam-diam jadi gram.
    weight_gross_g: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    weight_net_g: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    original_unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cooking_method: Mapped[str | None] = mapped_column(String(100), nullable=True)
    data_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    sumber_metode: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status_nutrisi_bahan: Mapped[str | None] = mapped_column(String(16), nullable=True)
    dataset_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="LEGACY")

    recipe: Mapped["Recipe"] = relationship(back_populates="ingredients")
    ingredient: Mapped["Ingredient | None"] = relationship()
