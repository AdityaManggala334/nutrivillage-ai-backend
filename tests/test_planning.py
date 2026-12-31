"""Uji meal planner: salin jadwal antar-hari & harga daftar belanja.

Harga bahan pada baris resep hasil impor dataset bernilai 0, jadi daftar
belanja harus jatuh ke harga pasar terbaru yang disetujui. Salin jadwal harus
menimpa hari tujuan utuh dalam satu transaksi.
"""

from __future__ import annotations

import os
import tempfile

import pytest
from fastapi import HTTPException
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import sessionmaker

os.environ.setdefault(
    "DATABASE_URL", "sqlite:///" + os.path.join(tempfile.gettempdir(), "nv_test_planning.db")
)
os.environ.setdefault("ENVIRONMENT", "development")

from app.db.session import Base  # noqa: E402
from app.models.catalog import (  # noqa: E402
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact, Region,
    SeasonalAvailability,
)
from app.models.content import FoodSafetyInfo  # noqa: E402
from app.models.enums import DayOfWeek, MealType, PriceStatus  # noqa: E402
from app.models.planning import (  # noqa: E402
    MealPlan, ShoppingList, ShoppingListItem, SystemConfig,
)
from app.models.price import Price, PriceHistory  # noqa: E402
from app.models.recipe import (  # noqa: E402
    Recipe, RecipeIngredient, RecipeNutrition, recipe_food_safety,
)
from app.models.standard import AnthropometryStandard, NutritionStandard  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.routers.planning import (  # noqa: E402
    _aggregate, _apply_recipes, _list_out, _scope_filters, copy_meal_plan_day,
)
from app.schemas.planning import MealPlanCopyIn  # noqa: E402
from app.services.dataset_import import impor_teks  # noqa: E402
from scripts.import_nutrivillage_dataset import BAWAAN, muat  # noqa: E402

TABEL = [Region, Ingredient, IngredientAllergen, NutritionFact, Price, PriceHistory,
         Recipe, RecipeIngredient,
         RecipeNutrition, SeasonalAvailability, LocalAvailability,
         NutritionStandard, AnthropometryStandard, SystemConfig,
         FoodSafetyInfo, recipe_food_safety, User, MealPlan,
         ShoppingList, ShoppingListItem]


@pytest.fixture(scope="module")
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL],
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        laporan = impor_teks(session, muat(BAWAAN), region_nama="Kabupaten Madiun")
        assert not laporan["error"], laporan["error"][:5]
        yield session


@pytest.fixture(scope="module")
def user(db):
    row = User(name="Uji Planner", email="planner@example.com",
               password_hash="x", role=UserRole.USER)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_harga_bahan_kosong_diisi_dari_pasar(db):
    ri = (
        db.query(RecipeIngredient)
        .join(Price, Price.ingredient_id == RecipeIngredient.ingredient_id)
        .filter(
            RecipeIngredient.unit == "g",
            RecipeIngredient.ingredient_id.isnot(None),
            Price.status == PriceStatus.APPROVED,
            Price.unit.in_(("kg", "liter", "l")),
        )
        .first()
    )
    assert ri is not None, "dataset uji tidak punya baris gram berharga"
    ri.estimated_price = 0
    db.flush()
    try:
        baris = _aggregate(db, [ri.recipe])
        assert baris, "agregasi kosong"
        assert sum(price for _, _, _, price in baris) > 0
    finally:
        db.rollback()


def _entry(user, day, slot, recipe, week="pekan-uji"):
    return MealPlan(user_id=user.id, recipe_id=recipe.id, day_of_week=day,
                    meal_type=slot, week_id=week, note=None)


def test_salin_hari_menimpa_tujuan(db, user):
    resep = db.query(Recipe).limit(2).all()
    db.add_all([
        _entry(user, DayOfWeek.SENIN, MealType.SARAPAN, resep[0]),
        _entry(user, DayOfWeek.SENIN, MealType.MAKAN_SIANG, resep[1]),
        # Sisa lama di hari tujuan harus hilang setelah disalin.
        _entry(user, DayOfWeek.SELASA, MealType.MAKAN_MALAM, resep[1]),
    ])
    db.commit()

    hasil = copy_meal_plan_day(
        MealPlanCopyIn(week_id="pekan-uji", from_day=DayOfWeek.SENIN,
                       to_day=DayOfWeek.SELASA),
        db=db, user=user,
    )
    assert [h.slot for h in hasil] == [MealType.SARAPAN, MealType.MAKAN_SIANG]
    assert all(h.day == DayOfWeek.SELASA for h in hasil)
    assert [h.recipe.id for h in hasil] == [resep[0].id, resep[1].id]


def test_salin_hari_sama_ditolak(db, user):
    with pytest.raises(HTTPException) as info:
        copy_meal_plan_day(
            MealPlanCopyIn(week_id="pekan-uji", from_day=DayOfWeek.SENIN,
                           to_day=DayOfWeek.SENIN),
            db=db, user=user,
        )
    assert info.value.status_code == 422


def test_salin_hari_kosong_ditolak(db, user):
    with pytest.raises(HTTPException) as info:
        copy_meal_plan_day(
            MealPlanCopyIn(week_id="pekan-uji", from_day=DayOfWeek.RABU,
                           to_day=DayOfWeek.KAMIS),
            db=db, user=user,
        )
    assert info.value.status_code == 400


def test_bahan_berharga_liter_tidak_lagi_nol(db):
    """Santan hanya punya harga approved per liter; fallback harus tetap jalan."""
    resep = (
        db.query(Recipe)
        .join(RecipeIngredient)
        .filter(RecipeIngredient.name == "Santan dengan air")
        .first()
    )
    assert resep is not None, "dataset uji tidak punya resep bersantan"
    baris = _aggregate(db, [resep])
    santan = next(row for row in baris if row[0] == "Santan dengan air")
    assert santan[3] > 0


def test_perbarui_daftar_menyimpan_centang_dan_catatan(db, user):
    """Regenerate dari jadwal tidak boleh menghapus kerja pengguna."""
    resep = db.query(Recipe).limit(2).all()
    _apply_recipes(db, user, resep, replace=True)
    daftar = db.query(ShoppingList).filter(ShoppingList.user_id == user.id).first()
    item = db.query(ShoppingListItem).filter(ShoppingListItem.list_id == daftar.id).first()
    assert item is not None
    item.checked = True
    daftar.notes = "beli di Pasar Sleko"
    db.commit()
    kunci = (item.name, item.unit)

    hasil = _list_out(db, _apply_recipes(db, user, resep, replace=True))
    assert hasil.note == "beli di Pasar Sleko"
    assert {(i.name, i.unit): i.checked for i in hasil.items}[kunci] is True


def test_agregat_skala_porsi_dan_sisa_belanja(db, user):
    """Belanja SPPG dikali jumlah siswa; centang memisahkan sudah/sisa."""
    resep = db.query(Recipe).limit(2).all()
    dasar = _aggregate(db, resep)
    skala = _aggregate(db, resep, multiplier=120)
    assert skala[0][2] == pytest.approx(dasar[0][2] * 120)
    assert skala[0][3] == pytest.approx(dasar[0][3] * 120)

    daftar = _apply_recipes(db, user, resep, replace=True, multiplier=2)
    hasil = _list_out(db, daftar)
    item = db.query(ShoppingListItem).filter(ShoppingListItem.list_id == daftar.id).first()
    item.checked = True
    db.commit()
    hasil = _list_out(db, daftar)
    checked = float(item.estimated_price)
    assert hasil.total_checked_cost == pytest.approx(checked)
    assert hasil.total_remaining_cost == pytest.approx(
        hasil.total_estimated_cost - checked
    )


def test_scope_sppg_mengabaikan_jadwal_keluarga():
    """Ringkasan dashboard memakai scope=sppg: hanya baris paket MBG."""
    sppg = " AND ".join(str(f) for f in _scope_filters(None, None, sppg_only=True))
    keluarga = " AND ".join(str(f) for f in _scope_filters(None, None))
    assert "school_id IS NOT NULL" in sppg
    assert "school_id IS NULL" in keluarga and "mbg_slot IS NULL" in keluarga
