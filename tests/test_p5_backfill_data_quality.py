"""Uji backfill metadata kualitas (Stage 5B.2A.2.6)."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.catalog import (
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact,
    NutritionVariant, Region, SeasonalAvailability,
)
from app.models.enums import (
    IngredientCategory, LocalLevel, MbgSlot, PriceSourceType, PriceStatus,
    RecipeCategory, SeasonalStatus,
)
from app.models.price import Price
from app.models.recipe import Recipe, RecipeIngredient
from app.services import nutrition_status as ns
from app.services.backfill_data_quality import (
    audit_data, backfill_data_quality, fingerprint_nilai,
)


@pytest.fixture()
def db():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        yield session


def _isi(db):
    region = Region(name='Kabupaten Madiun', province='Jawa Timur')
    db.add(region)
    db.flush()
    ins = Ingredient(
        code='B1', name='Bahan Uji', category=IngredientCategory.POKOK,
        unit='kg', mbg_slot=MbgSlot.POKOK, allergens=['kedelai', 'gluten'],
        data_status=None,
    )
    ins2 = Ingredient(
        code='B2', name='Bahan Kosong', category=IngredientCategory.SAYUR,
        unit='kg', allergens=[], data_status=None,
    )
    db.add_all([ins, ins2])
    db.flush()

    nilai = {
        'calories': 360, 'protein': None, 'carbs': 0, 'fat': 1, 'fiber': 0,
        'bdd_percent': 100, 'calcium_mg': 10, 'iron_mg': 1,
        'vitamin_a_mcg': 0, 'vitamin_c_mg': 0, 'sugar_g': 0, 'sodium_mg': 1,
    }
    nf = NutritionFact(
        ingredient_id=ins.id, **nilai, source='TKPI Uji', basis='100 g',
        condition='mentah', data_status=None, value_status=None,
        details={'kalori_kcal': '360'},
    )
    nf2 = NutritionFact(
        ingredient_id=ins2.id, calories=50, protein=2, carbs=5, fat=1,
        fiber=1, bdd_percent=80, calcium_mg=1, iron_mg=1,
        vitamin_a_mcg=1, vitamin_c_mg=1, sugar_g=1, sodium_mg=1,
        source='TKPI Uji', data_status='verified',
        value_status={'calories': {
            'status': 'verified', 'source_ref': 'TKPI-2017-001'}},
    )
    db.add_all([nf, nf2])
    resep = Recipe(
        code='R1', name='Menu Uji', category=RecipeCategory.LAUK,
        servings=2, meal_kind='komponen', source_recipe='Resep Uji',
        data_status=None, net_weight_g=500, cooked_weight_g=None,
    )
    db.add(resep)
    db.flush()
    ri = RecipeIngredient(
        recipe_id=resep.id, ingredient_id=ins.id, name='Bahan Uji',
        quantity=100, unit='ml', data_status=None, cooking_method='kukus',
    )
    db.add(ri)
    db.add(Price(
        ingredient_id=ins.id, region_id=region.id, price=15000, unit='kg',
        recorded_date=date(2026, 12, 1), source_type=PriceSourceType.MANUAL,
        source='Survei lokal', status=PriceStatus.APPROVED, data_status=None,
    ))
    db.add(Price(
        ingredient_id=ins2.id, region_id=region.id, price=10000, unit='kg',
        recorded_date=date(2026, 12, 1), source_type=PriceSourceType.MANUAL,
        source='asumsi_awal', status=PriceStatus.APPROVED, data_status=None,
    ))
    db.add(LocalAvailability(
        ingredient_id=ins.id, region_id=region.id, level=LocalLevel.AVAILABLE,
        source='SP2KP', data_status=None,
    ))
    db.add(SeasonalAvailability(
        ingredient_id=ins.id, month=1, status=SeasonalStatus.IN_SEASON,
        source=None, data_status=None,
    ))
    db.add(IngredientAllergen(
        ingredient_id=ins.id, token='kedelai', status='terverifikasi',
        source='uji-lab', data_status=None,
    ))
    db.commit()
    return ins, ins2, nf, nf2, resep, ri


def test_backfill_konservatif_tanpa_mengubah_nilai(db):
    ins, ins2, nf, nf2, resep, ri = _isi(db)
    fp0 = fingerprint_nilai(db)
    laporan = backfill_data_quality(db, apply=True)

    assert laporan['nilai_tidak_berubah'] is True
    assert fingerprint_nilai(db) == fp0
    assert laporan['jumlah_dilewati'] == 0

    db.expire_all()
    nf = db.get(NutritionFact, nf.id)
    nf2 = db.get(NutritionFact, nf2.id)
    # NULL tetap NULL -> unknown; nol numerik tetap nol -> unverified.
    assert nf.protein is None
    assert nf.value_status['protein'] == {'status': 'unknown'}
    assert float(nf.carbs) == 0.0
    assert nf.value_status['carbs'] == {'status': 'unverified'}
    assert float(nf.bdd_percent) == 100.0
    assert nf.value_status['bdd_percent'] == {'status': 'unverified'}
    assert len(nf.value_status) == len(ns.NUTRIEN)
    assert ns.validasi_value_status(
        nf.value_status,
        {k: getattr(nf, k) for k in ns.NUTRIEN},
        data_status=nf.data_status, source=nf.source,
        estimation_method=nf.estimation_method,
    ) == nf.value_status
    # Provenance lama dipertahankan.
    assert nf.source == 'TKPI Uji'
    assert nf.basis == '100 g'
    assert nf.condition == 'mentah'
    assert nf.details == {'kalori_kcal': '360'}
    assert nf.data_status == 'unverified'

    # Entri verified lama dan data_status record lama dipertahankan.
    assert nf2.value_status['calories'] == {
        'status': 'verified', 'source_ref': 'TKPI-2017-001'}
    assert nf2.value_status['protein'] == {'status': 'unverified'}
    assert nf2.data_status == 'verified'

    # Record status bahan/resep/harga/ketersediaan konservatif.
    assert db.get(Ingredient, ins.id).data_status == 'unverified'
    assert db.get(Ingredient, ins2.id).data_status == 'unverified'
    assert db.get(Recipe, resep.id).data_status == 'unverified'
    assert db.get(Recipe, resep.id).source_recipe == 'Resep Uji'
    assert db.get(RecipeIngredient, ri.id).data_status == 'unverified'
    assert db.get(RecipeIngredient, ri.id).unit == 'ml'
    harga = db.query(Price).order_by(Price.id).all()
    assert [h.data_status for h in harga] == ['unverified', 'unverified']
    assert [float(h.price) for h in harga] == [15000.0, 10000.0]
    lokal = db.query(LocalAvailability).one()
    assert lokal.data_status == 'unverified'
    assert lokal.level == LocalLevel.AVAILABLE
    musim = db.query(SeasonalAvailability).one()
    assert musim.data_status == 'unknown'

    # Bukti alergen ditambah dari legacy non-kosong; baris lama dipertahankan.
    alergen = db.query(IngredientAllergen).order_by(
        IngredientAllergen.id).all()
    pasangan = {(a.ingredient_id, a.token): a for a in alergen}
    lama = pasangan[(ins.id, 'kedelai')]
    assert lama.status == 'terverifikasi'
    assert lama.source == 'uji-lab'
    assert lama.data_status == 'unverified'
    baru = pasangan[(ins.id, 'gluten')]
    assert baru.status == 'kandidat'
    assert baru.source == 'legacy:ingredients.allergens'
    assert baru.data_status == 'unverified'
    assert all(a.ingredient_id == ins.id for a in alergen)
    assert not any(a.ingredient_id == ins2.id for a in alergen)
    assert any(d['ingredient_id'] == ins.id and d['token'] == 'gluten'
               for d in laporan['ditambah'])


def test_backfill_idempotent_dan_pratinjau_tidak_menulis(db):
    _isi(db)
    awal = audit_data(db)
    pratinjau = backfill_data_quality(db, apply=False)
    assert pratinjau['apply'] is False
    assert pratinjau['jumlah_perubahan'] > 0
    assert audit_data(db) == awal

    pertama = backfill_data_quality(db, apply=True)
    assert pertama['jumlah_perubahan'] > 0
    sesudah = audit_data(db)
    fp = fingerprint_nilai(db)

    kedua = backfill_data_quality(db, apply=True)
    assert kedua['jumlah_perubahan'] == 0
    assert kedua['jumlah_ditambah'] == 0
    assert kedua['perubahan'] == []
    assert audit_data(db) == sesudah
    assert fingerprint_nilai(db) == fp
    assert kedua['nilai_tidak_berubah'] is True


def test_backfill_menolak_promosi_dan_melewati_value_status_rusak(db):
    ins, ins2, nf, nf2, resep, ri = _isi(db)
    nf.value_status = {'calories': {
        'status': 'verified'}}  # verified tanpa source_ref: tidak valid
    db.commit()
    laporan = backfill_data_quality(db, apply=True)
    assert laporan['jumlah_dilewati'] == 1
    assert laporan['dilewati'][0]['tabel'] == 'nutrition_facts'
    db.expire_all()
    nf = db.get(NutritionFact, nf.id)
    assert nf.value_status == {'calories': {'status': 'verified'}}
    # Tidak ada status verified/reviewed/estimated baru yang dibuat.
    dibuat = [p for p in laporan['perubahan'] if p['kolom'] == 'data_status']
    assert {p['sesudah'] for p in dibuat} <= {'unverified', 'unknown'}
    for row in laporan['ditambah']:
        assert row['status'] == 'kandidat'
        assert row['data_status'] == 'unverified'
