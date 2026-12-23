"""Regresi P0 hasil audit.

Mengunci enam perbaikan: satuan tak dikenal ditolak, natrium garam bersumber,
alergen tidak disamakan, NULL != 0, katalog komponen jalan, 120 hidangan utuh.
"""
from __future__ import annotations

import csv
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
NEW = ROOT.parent
DATA_V2 = NEW / 'DatasetV2' / 'NutriVillage_AI_Dataset_FINAL_UJI'

from app.db.session import Base  # noqa: E402
from app.models.content import FoodSafetyInfo  # noqa: E402
from app.models.catalog import (  # noqa: E402
    Ingredient, LocalAvailability, NutritionFact, Region, SeasonalAvailability,
)
from app.models.enums import (  # noqa: E402
    IngredientCategory, MbgSlot, PriceSourceType, PriceStatus, RecipeCategory,
)
from app.models.planning import SystemConfig  # noqa: E402
from app.models.price import Price, PriceHistory  # noqa: E402
from app.models.recipe import (  # noqa: E402
    Recipe, RecipeIngredient, RecipeNutrition, recipe_food_safety,
)
from app.models.standard import AnthropometryStandard, NutritionStandard  # noqa: E402
from app.schemas.recommendation import ProfilKeluargaIn  # noqa: E402
from app.services import engine_data, nutrition_core as core, recommender  # noqa: E402
from app.services.dataset_import import _angka  # noqa: E402
from app.services.engine_data import SatuanTidakDikenal, _gram  # noqa: E402

TABEL = [Region, Ingredient, NutritionFact, Price, PriceHistory,
         Recipe, RecipeIngredient, RecipeNutrition, SeasonalAvailability,
         LocalAvailability, NutritionStandard, AnthropometryStandard,
         SystemConfig, FoodSafetyInfo, recipe_food_safety]

BAHAN = [
    # (kode, nama, kategori, slot, kcal, protein, harga/kg)
    ('B1', 'Beras', IngredientCategory.POKOK, MbgSlot.POKOK, 360, 7.0, 13000),
    ('B2', 'Ayam', IngredientCategory.PROTEIN, MbgSlot.HEWANI, 300, 25.0, 37000),
    ('B3', 'Tempe', IngredientCategory.PROTEIN, MbgSlot.NABATI, 200, 18.0, 12000),
    ('B4', 'Bayam', IngredientCategory.SAYUR, MbgSlot.SAYUR, 30, 3.0, 10000),
    ('B5', 'Pisang', IngredientCategory.BUAH, MbgSlot.BUAH, 90, 1.0, 15000),
    ('B6', 'Susu', IngredientCategory.SUSU, MbgSlot.SUSU, 60, 3.0, 20000),
]

MENU = [
    ('R1', 'Nasi', RecipeCategory.MAKANAN_UTAMA, 'B1', 150, 360, 7.0),
    ('R2', 'Ayam Bakar', RecipeCategory.LAUK, 'B2', 80, 300, 25.0),
    ('R3', 'Tempe Bacem', RecipeCategory.LAUK, 'B3', 80, 200, 18.0),
    ('R4', 'Tumis Bayam', RecipeCategory.SAYUR, 'B4', 100, 30, 3.0),
    ('R5', 'Pisang', RecipeCategory.CAMILAN, 'B5', 100, 90, 1.0),
    ('R6', 'Susu', RecipeCategory.MINUMAN, 'B6', 200, 60, 3.0),
]


@pytest.fixture()
def db():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(
        engine, tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL])
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as s:
        s.add(NutritionStandard(
            code='A19M', age_group='19-29 tahun', sex='Laki-laki',
            energy_kcal=2650, protein_g=65, fat_g=75, carb_g=415, fiber_g=37,
            calcium_mg=1000, iron_mg=13, vitamin_a_mcg=750, vitamin_c_mg=90,
            sodium_mg=1500))
        s.add(Region(name='Kabupaten Madiun'))
        id_bahan = {}
        for kode, nama, kat, slot, kcal, prot, harga in BAHAN:
            ins = Ingredient(code=kode, name=nama, category=kat, unit='kg',
                             mbg_slot=slot, allergens=[])
            s.add(ins)
            s.flush()
            id_bahan[kode] = ins.id
            s.add(NutritionFact(
                ingredient_id=ins.id, calories=kcal, protein=prot, carbs=20,
                fat=2, fiber=1, bdd_percent=100, calcium_mg=50, iron_mg=2,
                vitamin_a_mcg=100, vitamin_c_mg=5, sugar_g=1, sodium_mg=10))
            s.add(Price(ingredient_id=ins.id, price=harga, unit='kg',
                        recorded_date=date(2026, 12, 9),
                        source_type=PriceSourceType.MANUAL,
                        source='uji', status=PriceStatus.APPROVED))
        for kode, nama, kat, bahan_kode, gram, _, _ in MENU:
            r = Recipe(code=kode, name=nama, category=kat, servings=1,
                       meal_kind='komponen')
            s.add(r)
            s.flush()
            s.add(RecipeIngredient(recipe_id=r.id, ingredient_id=id_bahan[bahan_kode],
                                   name=nama, quantity=gram, unit='g'))
        s.commit()
        yield s


PROFIL = dict(
    daily_budget=60_000, region='Kabupaten Madiun', meals_per_day=3,
    include_susu=True, members=[dict(
        name='Budi', age=30, gender='laki-laki', weight_kg=65, height_cm=170,
        activity_level='sedang', allergies=[])])


# ---------------------------------------------------------------- 1. satuan
def test_satuan_dikenal_dan_asing():
    assert _gram(100, 'g') == 100
    assert _gram(1, 'kg') == 1000
    assert _gram(50, 'ml') == 50
    with pytest.raises(SatuanTidakDikenal):
        _gram(1, 'karung')        # dulu diam-diam menjadi 1.000 g
    with pytest.raises(SatuanTidakDikenal):
        _gram(1, '')


def test_menu_bersatuan_asing_ditolak_bukan_ditebak(db):
    ins = db.query(Ingredient).filter_by(code='B1').one()
    r = Recipe(code='X1', name='Menu Satuan Asing', category=RecipeCategory.LAUK,
               servings=1, meal_kind='komponen')
    db.add(r)
    db.flush()
    db.add(RecipeIngredient(recipe_id=r.id, ingredient_id=ins.id, name='Beras',
                            quantity=1, unit='gelondong'))
    db.commit()
    snap = engine_data.bangun_snapshot(db)
    assert snap['menu_tidak_valid'], 'menu bersatuan asing harus dilaporkan'
    assert 'gelondong' in snap['satuan_tidak_dikenal']
    assert str(r.id) not in snap['menu']


# ------------------------------------------------------------- 2. natrium garam
def test_natrium_garam_bersumber_bukan_tkpi():
    p = DATA_V2 / '03_komposisi_gizi.csv'
    if not p.exists():
        pytest.skip('Dataset V2 tidak ada di lingkungan ini')
    with open(p, encoding='utf-8-sig') as fh:
        garam = next(r for r in csv.DictReader(fh) if r['id_bahan'] == 'BP0056')
    assert float(garam['natrium_mg']) == pytest.approx(39300.0)
    assert garam['status_sumber'] == 'bukan_tkpi_bukan_analisis_lab'
    assert 'nacl' in (garam['catatan'] + garam['sumber_nilai']).lower()


# --------------------------------------------------------------- 3. alergen
@pytest.mark.parametrize('teks, token, status', [
    ('gandum/gluten', ('gandum', 'gluten'), 'diketahui'),
    ('telur (tergantung produk)', ('telur',), 'belum_pasti'),
    ('tidak teridentifikasi dari nama bahan generik', (), 'belum_diketahui'),
    ('kedelai', ('kedelai',), 'diketahui'),
    ('susu kedelai', ('kedelai',), 'diketahui'),   # bukan susu sapi
    ('santan', ('kelapa',), 'diketahui'),
])
def test_token_alergen(teks, token, status):
    assert core.token_alergen(teks) == (token, status)


def test_alergen_tidak_saling_tertukar():
    assert core.normal_alergen(['gluten']) == ['gluten']
    assert core.normal_alergen(['gandum']) == ['gandum']
    assert core.normal_alergen(['milk']) == ['susu']
    # kedelai tidak pernah menjadi susu
    assert 'susu' not in core.normal_alergen(['kedelai'])
    # gandum dan gluten tetap dua token terpisah di sisi bahan
    token, _ = core.token_alergen('gandum/gluten')
    assert set(token) == {'gandum', 'gluten'}


# ------------------------------------------------------------- 4. NULL != 0
def test_angka_kosong_menjadi_none_bukan_nol():
    assert _angka('') is None
    assert _angka(None) is None
    assert _angka('0') == 0.0


def test_gizi_tidak_tersedia_ditandai(db):
    ins = Ingredient(code='B9', name='Bumbu Tanpa Gizi',
                     category=IngredientCategory.BUMBU, unit='kg')
    db.add(ins)
    db.flush()
    r = Recipe(code='X2', name='Menu Tanpa Gizi', category=RecipeCategory.LAUK,
               servings=1, meal_kind='komponen')
    db.add(r)
    db.flush()
    db.add(RecipeIngredient(recipe_id=r.id, ingredient_id=ins.id,
                            name='Bumbu Tanpa Gizi', quantity=10, unit='g'))
    db.commit()
    snap = engine_data.bangun_snapshot(db)
    menu = snap['menu'][str(r.id)]
    assert 'kalori' in menu['gizi_tidak_tersedia']
    # tidak dibangun sebagai 0 kkal yang terlihat sah
    assert menu['kalori'] == 0


# --------------------------------------------------------- 5. mode komponen
def test_katalog_komponen_jalan_tanpa_mode_hidangan(db):
    hasil = recommender.rekomendasi_keluarga(
        db, ProfilKeluargaIn(**PROFIL), mode='hidangan')
    assert hasil['status'] == 'ok', hasil.get('alasan')
    assert any('diturunkan ke komponen' in p for p in hasil['penyesuaian'])
    assert hasil['waktu_makan'], 'katalog komponen harus tetap menghasilkan paket'


# ------------------------------------------------------- 6. 120 menu utuh
def test_120_hidangan_tetap_utuh():
    p = DATA_V2 / '01_master_hidangan.csv'
    if not p.exists():
        pytest.skip('Dataset V2 tidak ada di lingkungan ini')
    with open(p, encoding='utf-8-sig') as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 120
    assert len({r['id_hidangan'] for r in rows}) == 120
