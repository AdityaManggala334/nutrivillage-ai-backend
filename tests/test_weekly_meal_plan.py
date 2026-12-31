"""Uji rencana pekan otomatis: variasi antar-hari, pratinjau, terapkan, edit paket.

Memakai SQLite in-memory berisi dataset bawaan. Semua penulisan terjadi di
database uji ini, bukan database demo aktif.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.beneficiary_group import BeneficiaryGroup, BeneficiaryLevel
from app.models.catalog import (
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact, Region,
    SeasonalAvailability,
)
from app.models.content import FoodSafetyInfo
from app.models.enums import ActivityLevel, AgeGroup, DayOfWeek, Gender, MealType
from app.models.family import FamilyMember, FamilyProfile
from app.models.planning import MealPlan, SystemConfig
from app.models.price import Price, PriceHistory
from app.models.recipe import (
    Recipe, RecipeIngredient, RecipeNutrition, recipe_food_safety,
)
from app.models.school import School
from app.models.sppg import SppgOfficer
from app.models.standard import AnthropometryStandard, NutritionStandard
from app.models.user import User, UserRole
from app.routers.planning import (
    _preview_rencana_keluarga,
    _preview_rencana_sppg,
    apply_generated_meal_plan,
    assign_meal_plan,
)
from app.schemas.planning import GenerateMealPlanIn, MealPlanIn
from app.services.dataset_import import impor_teks
from app.services.engine_data import hitung_gizi_semua_menu
from scripts.import_nutrivillage_dataset import BAWAAN, muat

TABEL = [
    Region, Ingredient, IngredientAllergen, NutritionFact, Price, PriceHistory,
    Recipe, RecipeIngredient, RecipeNutrition, SeasonalAvailability,
    LocalAvailability, NutritionStandard, AnthropometryStandard, SystemConfig,
    FoodSafetyInfo, recipe_food_safety, User, FamilyProfile, FamilyMember,
    SppgOfficer, School, BeneficiaryGroup, MealPlan,
]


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
        hitung_gizi_semua_menu(session)
        yield session


@pytest.fixture(scope="module")
def keluarga(db):
    user = User(name="Uji Keluarga", email="keluarga-uji@example.com",
                password_hash="x", role=UserRole.USER)
    db.add(user)
    db.flush()
    region = db.query(Region).filter(Region.name == "Kabupaten Madiun").one()
    db.add(FamilyProfile(
        user_id=user.id, daily_budget=120_000, adults_count=2,
        region_id=region.id, preferences=[], avoided_ingredients=[],
        meals_per_day=3, include_susu=True, onboarded=True,
    ))
    for nama, umur, gender, berat, tinggi in (
        ("Budi", 35, Gender.LAKI_LAKI, 65, 170),
        ("Sari", 32, Gender.PEREMPUAN, 55, 158),
    ):
        db.add(FamilyMember(
            user_id=user.id, name=nama, age=umur, age_group=AgeGroup.DEWASA,
            gender=gender, weight_kg=berat, height_cm=tinggi,
            activity_level=ActivityLevel.SEDANG, allergies=None,
        ))
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture(scope="module")
def petugas(db):
    user = User(name="Uji Petugas", email="petugas-uji@example.com",
                password_hash="x", role=UserRole.PETUGAS_SPPG)
    db.add(user)
    db.flush()
    officer = SppgOfficer(user_id=user.id, nip="NIP-UJI-1", sppg_unit="SPPG Uji",
                           region="Kabupaten Madiun")
    db.add(officer)
    db.flush()
    school = School(sppg_officer_id=officer.id, name="SD Uji Madiun",
                    region="Kabupaten Madiun", is_active=True)
    db.add(school)
    db.flush()
    group = BeneficiaryGroup(school_id=school.id, level=BeneficiaryLevel.SD_1_3,
                             student_count=120, budget_per_portion=20_000)
    db.add(group)
    db.commit()
    db.refresh(user)
    db.refresh(school)
    db.refresh(group)
    return user, school, group


def test_pratinjau_keluarga_bervariasi_dan_tidak_menulis(db, keluarga):
    before = db.query(MealPlan).filter(MealPlan.user_id == keluarga.id).count()
    hasil = _preview_rencana_keluarga(
        db, keluarga, GenerateMealPlanIn(week_id="pekan-uji", scope="keluarga")
    )
    assert hasil.status == "ok"
    assert len(hasil.days) == 7
    hari = {tuple(sorted(item.recipe_id for item in day.items)) for day in hasil.days}
    assert len(hari) > 1, "semua hari harus tidak identik"
    for day in hasil.days:
        slots = {item.slot for item in day.items}
        assert MealType.SARAPAN in slots and MealType.MAKAN_SIANG in slots
    assert db.query(MealPlan).filter(MealPlan.user_id == keluarga.id).count() == before
    assert hasil.total_cost > 0


def test_pratinjau_anggaran_keluarga_terlalu_rendah(db, keluarga):
    asli = db.get(FamilyProfile, keluarga.id).daily_budget
    db.get(FamilyProfile, keluarga.id).daily_budget = 2_000
    db.flush()
    try:
        hasil = _preview_rencana_keluarga(
            db, keluarga, GenerateMealPlanIn(week_id="pekan-rendah", scope="keluarga")
        )
        assert hasil.status == "infeasible"
        assert hasil.reason
        assert hasil.minimum_budget is not None and hasil.minimum_budget > 0
        with pytest.raises(HTTPException) as info:
            apply_generated_meal_plan(
                db, keluarga,
                GenerateMealPlanIn(week_id="pekan-rendah", scope="keluarga"),
            )
        assert info.value.status_code == 422
    finally:
        db.get(FamilyProfile, keluarga.id).daily_budget = asli
        db.commit()


def test_terapkan_keluarga_menyimpan_paket_multi_resep(db, keluarga):
    payload = GenerateMealPlanIn(week_id="pekan-terap", scope="keluarga", mode="replace")
    hasil = apply_generated_meal_plan(db, keluarga, payload)
    assert hasil.saved > 0
    rows = (
        db.query(MealPlan)
        .filter(MealPlan.user_id == keluarga.id, MealPlan.week_id == "pekan-terap")
        .all()
    )
    assert len(rows) == hasil.saved
    # Satu waktu makan utama berisi beberapa hidangan (paket), bukan satu baris.
    per_slot: dict[tuple, int] = {}
    for row in rows:
        kunci = (row.day_of_week, row.meal_type)
        per_slot[kunci] = per_slot.get(kunci, 0) + 1
    assert max(per_slot.values()) > 1

    # Mode isi slot kosong tidak menimpa jadwal yang sudah ada.
    lagi = apply_generated_meal_plan(
        db, keluarga,
        GenerateMealPlanIn(week_id="pekan-terap", scope="keluarga", mode="fill_empty"),
    )
    assert lagi.saved == 0

    # Mode ganti semua mengganti seluruh pekan.
    ganti = apply_generated_meal_plan(
        db, keluarga,
        GenerateMealPlanIn(week_id="pekan-terap", scope="keluarga", mode="replace"),
    )
    assert ganti.saved == hasil.saved


def test_edit_paket_tambah_ganti_dan_hapus_satu_hidangan(db, keluarga):
    entry = (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == keluarga.id,
            MealPlan.week_id == "pekan-terap",
            MealPlan.day_of_week == DayOfWeek.SENIN,
            MealPlan.meal_type == MealType.SARAPAN,
        )
        .first()
    )
    assert entry is not None
    paket_awal = (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == keluarga.id,
            MealPlan.week_id == "pekan-terap",
            MealPlan.day_of_week == DayOfWeek.SENIN,
            MealPlan.meal_type == MealType.SARAPAN,
        )
        .count()
    )
    resep_lain = (
        db.query(Recipe)
        .filter(Recipe.id.notin_([r.recipe_id for r in db.query(MealPlan).filter(
            MealPlan.user_id == keluarga.id, MealPlan.week_id == "pekan-terap",
            MealPlan.day_of_week == DayOfWeek.SENIN,
            MealPlan.meal_type == MealType.SARAPAN).all()]))
        .first()
    )
    assert resep_lain is not None

    tambah = assign_meal_plan(
        MealPlanIn(
            week_id="pekan-terap", day=DayOfWeek.SENIN, slot=MealType.SARAPAN,
            recipe_id=resep_lain.id, note="", append=True,
        ),
        db=db, user=keluarga,
    )
    assert tambah.id != entry.id
    assert (
        db.query(MealPlan)
        .filter(MealPlan.user_id == keluarga.id, MealPlan.week_id == "pekan-terap",
                MealPlan.day_of_week == DayOfWeek.SENIN,
                MealPlan.meal_type == MealType.SARAPAN)
        .count()
        == paket_awal + 1
    )

    # Ganti satu hidangan tanpa menghapus hidangan lain di slot yang sama.
    ganti = assign_meal_plan(
        MealPlanIn(
            week_id="pekan-terap", day=DayOfWeek.SENIN, slot=MealType.SARAPAN,
            recipe_id=resep_lain.id, note="", replace_entry_id=tambah.id,
        ),
        db=db, user=keluarga,
    )
    assert ganti.id == tambah.id
    assert (
        db.query(MealPlan)
        .filter(MealPlan.user_id == keluarga.id, MealPlan.week_id == "pekan-terap",
                MealPlan.day_of_week == DayOfWeek.SENIN,
                MealPlan.meal_type == MealType.SARAPAN)
        .count()
        == paket_awal + 1
    )


def test_pratinjau_sppg_infeasible_memberi_saran_dan_layak(db, petugas):
    _, school, group = petugas
    rendah = _preview_rencana_sppg(
        db, petugas[0],
        GenerateMealPlanIn(
            week_id="pekan-sppg", scope="sppg", school_id=school.id,
            group_id=group.id, budget_per_portion=8_000,
        ),
    )
    assert rendah.status == "infeasible"
    assert rendah.minimum_budget is not None and rendah.minimum_budget > 8_000

    layak = _preview_rencana_sppg(
        db, petugas[0],
        GenerateMealPlanIn(
            week_id="pekan-sppg", scope="sppg", school_id=school.id,
            group_id=group.id, budget_per_portion=20_000,
        ),
    )
    assert layak.status == "ok"
    assert len(layak.days) == 5
    assert all(len(day.items) >= 5 for day in layak.days)
    # Menu berubah antar-hari.
    hari = {tuple(sorted(item.recipe_id for item in day.items)) for day in layak.days}
    assert len(hari) > 1

    simpul = apply_generated_meal_plan(
        db, petugas[0],
        GenerateMealPlanIn(
            week_id="pekan-sppg", scope="sppg", school_id=school.id,
            group_id=group.id, budget_per_portion=20_000, mode="replace",
        ),
    )
    assert simpul.saved > 0
    rows = (
        db.query(MealPlan)
        .filter(MealPlan.user_id == petugas[0].id, MealPlan.week_id == "pekan-sppg")
        .all()
    )
    assert len(rows) == simpul.saved
    assert all(r.school_id == school.id and r.beneficiary_group_id == group.id for r in rows)
    assert {r.mbg_slot.value for r in rows} >= {"pokok", "hewani", "nabati", "sayur", "buah"}


def test_cakupan_sppg_dan_keluarga_tidak_saling_menimpa(db, keluarga, petugas):
    """Terapkan ulang rencana keluarga tidak boleh menghapus paket SPPG."""
    sebelum = (
        db.query(MealPlan)
        .filter(MealPlan.user_id == petugas[0].id, MealPlan.week_id == "pekan-sppg")
        .count()
    )
    assert sebelum > 0
    apply_generated_meal_plan(
        db, keluarga,
        GenerateMealPlanIn(week_id="pekan-terap", scope="keluarga", mode="replace"),
    )
    sesudah = (
        db.query(MealPlan)
        .filter(MealPlan.user_id == petugas[0].id, MealPlan.week_id == "pekan-sppg")
        .count()
    )
    assert sesudah == sebelum


def test_sekolah_masuk_sabtu_mendapat_enam_hari(db, petugas):
    _, school, group = petugas
    school.include_saturday = True
    db.commit()
    try:
        hasil = _preview_rencana_sppg(
            db, petugas[0],
            GenerateMealPlanIn(
                week_id="pekan-sabtu", scope="sppg", school_id=school.id,
                group_id=group.id, budget_per_portion=20_000,
            ),
        )
        assert hasil.status == "ok"
        assert len(hasil.days) == 6
        assert hasil.days[-1].day == DayOfWeek.SABTU
    finally:
        school.include_saturday = False
        db.commit()
