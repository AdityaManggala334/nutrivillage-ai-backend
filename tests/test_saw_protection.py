"""Gerbang Tahap 1 — proteksi SAW (S1–S13b).

Mengunci konstanta, formula, normalisasi, dan golden ranking. Jika salah satu
konstanta SAW berubah, test ini harus gagal — bukan disesuaikan.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
NEW = ROOT.parent

from app.db.session import Base  # noqa: E402
from app.models.catalog import (  # noqa: E402
    Ingredient, LocalAvailability, NutritionFact, Region, SeasonalAvailability,
)
from app.models.content import FoodSafetyInfo  # noqa: E402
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

FIXTURE = ROOT / 'tests' / 'fixtures'
GOLDEN = json.loads((FIXTURE / 'saw_golden.json').read_text(encoding='utf-8'))
BASELINE = json.loads((FIXTURE / 'saw_baseline.json').read_text(encoding='utf-8'))

BOBOT_SAH = {
    'hemat': {'N': 0.30, 'A': 0.40, 'M': 0.15, 'L': 0.15},
    'tinggi-protein': {'N': 0.50, 'A': 0.20, 'M': 0.15, 'L': 0.15},
    'rendah-lemak': {'N': 0.45, 'A': 0.25, 'M': 0.15, 'L': 0.15},
    'pangan-lokal': {'N': 0.30, 'A': 0.20, 'M': 0.15, 'L': 0.35},
}


# --------------------------------------------------------------------- S1–S6
def test_s1_bobot_goal_identik():
    assert recommender.BOBOT_GOAL == BOBOT_SAH


def test_s2_bobot_saw_baku_identik():
    assert core.BOBOT_SAW_BAKU == {'N': 0.40, 'A': 0.30, 'M': 0.15, 'L': 0.15}


@pytest.mark.parametrize('goal,bobot', list(BOBOT_SAH.items()))
def test_s3_setiap_profil_berjumlah_satu(goal, bobot):
    assert abs(sum(bobot.values()) - 1.0) < 1e-9


def test_s4_system_config_seimbang():
    db = Path.home() / '.nutrivillage' / 'nv_demo.db'
    if not db.exists():
        pytest.skip('database development tidak tersedia')
    con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    nilai = dict(con.execute('SELECT config_key, config_value FROM system_config'))
    con.close()
    assert float(nilai['weight_nutrition']) == 0.40
    assert float(nilai['weight_budget']) == 0.30
    assert float(nilai['weight_local']) == 0.15
    assert float(nilai['weight_seasonal']) == 0.15


def test_s5_frontend_sama_dengan_backend():
    path = (NEW / 'nutrivillage-ai-frontend-main' / 'web-next' / 'src'
            / 'lib' / 'constants.ts')
    if not path.exists():
        pytest.skip('frontend tidak tersedia')
    teks = path.read_text(encoding='utf-8')
    blok = re.search(r'GOAL_WEIGHTS[^{]*\{(.*?)\n\};', teks, re.S)
    assert blok, 'GOAL_WEIGHTS tidak ditemukan'
    for goal, bobot in [('seimbang', core.BOBOT_SAW_BAKU), *BOBOT_SAH.items()]:
        pola = rf'''["']?{goal}["']?\s*:\s*\{{\s*nutrition:\s*([\d.]+)\s*,\s*budget:\s*([\d.]+)\s*,\s*local:\s*([\d.]+)\s*,\s*season:\s*([\d.]+)'''
        m = re.search(pola, blok.group(1))
        assert m, f'{goal} tidak ditemukan di frontend'
        n, a, l, s = (float(x) / 100 for x in m.groups())
        assert n == pytest.approx(bobot['N']), goal
        assert a == pytest.approx(bobot['A']), goal
        assert l == pytest.approx(bobot['L']), goal
        assert s == pytest.approx(bobot['M']), goal


def test_s6_batas_lemak_identik():
    assert recommender.BATAS_LEMAK_PCT == 0.30


# ----------------------------------------------------------------------- S8
def test_s8_rasio_skor_golden():
    for rasio, nilai in BASELINE['konstanta']['rasio_skor'].items():
        assert core.rasio_skor(float(rasio)) == pytest.approx(nilai, abs=1e-12), rasio


# ----------------------------------------------------------------------- S9
def test_s9_golden_ranking():
    inp = GOLDEN['input']
    kandidat = [dict(k) for k in GOLDEN['kandidat']]
    assert len(GOLDEN['profil']) == 5
    for nama, profil in GOLDEN['profil'].items():
        assert profil['bobot'] == (core.BOBOT_SAW_BAKU if nama == 'seimbang'
                                   else BOBOT_SAH[nama])
        hasil = core.skor_slot([dict(k) for k in kandidat], inp['tk'], inp['tp'],
                               inp['mikro'], inp['plafon'], profil['bobot'], (), ())
        harap = profil['ranking']
        assert [m['menu_id'] for m in hasil[:len(harap)]] == [m['menu_id'] for m in harap]
        for dapat, mau in zip(hasil, harap):
            for kunci in ('N', 'A', 'M', 'L', 'SAW', 'rasio_kcal', 'rasio_prot'):
                assert dapat[kunci] == pytest.approx(mau[kunci], abs=1e-9), (
                    nama, mau['menu_id'], kunci)


# ---------------------------------------------------------------------- S10
def test_s10_bobot_tidak_berubah_oleh_distribusi(monkeypatch):
    inp = GOLDEN['input']
    bobot = dict(BOBOT_SAH['tinggi-protein'])
    salinan = dict(bobot)
    dasar = core.skor_slot([dict(k) for k in GOLDEN['kandidat']], inp['tk'],
                           inp['tp'], inp['mikro'], inp['plafon'], bobot, (), ())
    assert bobot == salinan, 'skor_slot tidak boleh mengubah bobot'
    # Mengubah distribusi sesi tidak boleh mengubah skor SAW sama sekali.
    monkeypatch.setitem(core.MEAL_SHARES, 2, (0.90, 0.10))
    lagi = core.skor_slot([dict(k) for k in GOLDEN['kandidat']], inp['tk'],
                          inp['tp'], inp['mikro'], inp['plafon'], bobot, (), ())
    assert [round(m['SAW'], 12) for m in dasar] == [round(m['SAW'], 12) for m in lagi]


# ------------------------------------------------------------------ S11–S12
def test_s11_slot_share_identik():
    assert core.SLOT_SHARE == {
        'pokok': {'kcal': 0.35, 'protein': 0.10, 'biaya': 0.18},
        'hewani': {'kcal': 0.15, 'protein': 0.45, 'biaya': 0.35},
        'nabati': {'kcal': 0.12, 'protein': 0.20, 'biaya': 0.12},
        'sayur': {'kcal': 0.08, 'protein': 0.05, 'biaya': 0.08},
        'buah': {'kcal': 0.10, 'protein': 0.02, 'biaya': 0.12},
        'susu': {'kcal': 0.20, 'protein': 0.18, 'biaya': 0.15},
    }


def test_s12_batas_ggl_identik():
    assert core.BATAS_GULA_G == 15.0
    assert core.BATAS_NATRIUM_MG == 600.0
    assert core.BOBOT_MIKRO == 0.30


# ---------------------------------------------------------------------- S13
def _banding_golden(bobot_override=None):
    """True bila skor saat ini menyimpang dari golden."""
    inp = GOLDEN['input']
    profil = GOLDEN['profil']['seimbang']
    bobot = dict(profil['bobot'])
    if bobot_override:
        bobot.update(bobot_override)
    hasil = core.skor_slot([dict(k) for k in GOLDEN['kandidat']], inp['tk'],
                           inp['tp'], inp['mikro'], inp['plafon'], bobot, (), ())
    for dapat, mau in zip(hasil, profil['ranking']):
        if abs(dapat['SAW'] - mau['SAW']) > 1e-6:
            return True
    return False


def _urutan(bobot_override=None):
    inp = GOLDEN['input']
    profil = GOLDEN['profil']['seimbang']
    bobot = dict(profil['bobot'])
    if bobot_override:
        bobot.update(bobot_override)
    hasil = core.skor_slot([dict(k) for k in GOLDEN['kandidat']], inp['tk'],
                           inp['tp'], inp['mikro'], inp['plafon'], bobot, (), ())
    return [m['menu_id'] for m in hasil]


def test_s13_perubahan_bobot_satu_persen_terdeteksi():
    assert _banding_golden() is False, 'baseline harus cocok'
    for dimensi in ('N', 'A', 'M', 'L'):
        dasar = GOLDEN['profil']['seimbang']['bobot'][dimensi]
        naik = {dimensi: dasar * 1.01}
        assert _banding_golden(naik) is True, (
            f'perubahan bobot {dimensi} 1% harus terdeteksi')


def test_s13_skor_terdeteksi_walau_urutan_tetap():
    """Bukti deteksi tidak bergantung pada perubahan urutan ranking."""
    urutan_dasar = _urutan()
    for dimensi in ('N', 'A', 'M', 'L'):
        dasar = GOLDEN['profil']['seimbang']['bobot'][dimensi]
        naik = {dimensi: dasar * 1.01}
        if _urutan(naik) == urutan_dasar:
            assert _banding_golden(naik) is True
            return
    pytest.skip('tidak ada dimensi yang mengubah skor tanpa mengubah urutan')


# --------------------------------------------------------------------- S13b
TABEL = [Region, Ingredient, NutritionFact, Price, PriceHistory, Recipe,
         RecipeIngredient, RecipeNutrition, SeasonalAvailability,
         LocalAvailability, NutritionStandard, AnthropometryStandard,
         SystemConfig, FoodSafetyInfo, recipe_food_safety]


@pytest.fixture()
def db_lemak():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(
        engine, tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL])
    S = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with S() as s:
        s.add(NutritionStandard(code='A19M', age_group='19-29 tahun',
                                sex='Laki-laki', energy_kcal=2650, protein_g=65,
                                fat_g=75, carb_g=415, fiber_g=37, calcium_mg=1000,
                                iron_mg=13, vitamin_a_mcg=750, vitamin_c_mg=90,
                                sodium_mg=1500))
        s.add(Region(name='Kabupaten Madiun'))
        # ayam rendah lemak (6%) dan ayam tinggi lemak (32%)
        data = [
            ('B1', 'Beras', IngredientCategory.POKOK, MbgSlot.POKOK, 360, 7, 13000),
            ('B2', 'Ayam Rendah Lemak', IngredientCategory.PROTEIN, MbgSlot.HEWANI, 280, 25, 40000),
            ('B3', 'Ayam Tinggi Lemak', IngredientCategory.PROTEIN, MbgSlot.HEWANI, 280, 25, 30000),
            ('B4', 'Tempe', IngredientCategory.PROTEIN, MbgSlot.NABATI, 200, 18, 12000),
            ('B5', 'Bayam', IngredientCategory.SAYUR, MbgSlot.SAYUR, 30, 3, 10000),
            ('B6', 'Pisang', IngredientCategory.BUAH, MbgSlot.BUAH, 90, 1, 15000),
            ('B7', 'Susu', IngredientCategory.SUSU, MbgSlot.SUSU, 60, 3, 20000),
        ]
        idb = {}
        for kode, nama, kat, slot, kcal, prot, harga in data:
            ins = Ingredient(code=kode, name=nama, category=kat, unit='kg',
                             mbg_slot=slot, allergens=[])
            s.add(ins)
            s.flush()
            idb[kode] = ins.id
            lemak = 10.0 if kode == 'B3' else 2.0   # B3: 90/280 = 32% energi
            s.add(NutritionFact(ingredient_id=ins.id, calories=kcal, protein=prot,
                                carbs=20, fat=lemak, fiber=1, bdd_percent=100,
                                calcium_mg=50, iron_mg=2, vitamin_a_mcg=100,
                                vitamin_c_mg=5, sugar_g=0, sodium_mg=10))
            s.add(Price(ingredient_id=ins.id, price=harga, unit='kg',
                        recorded_date=date(2026, 12, 9),
                        source_type=PriceSourceType.MANUAL, source='uji',
                        status=PriceStatus.APPROVED))
        menu = [('R1', 'Nasi', RecipeCategory.MAKANAN_UTAMA, 'B1', 150),
                ('R2', 'Ayam Rendah Lemak', RecipeCategory.LAUK, 'B2', 100),
                ('R3', 'Ayam Tinggi Lemak', RecipeCategory.LAUK, 'B3', 100),
                ('R4', 'Tempe', RecipeCategory.LAUK, 'B4', 80),
                ('R5', 'Bayam', RecipeCategory.SAYUR, 'B5', 100),
                ('R6', 'Pisang', RecipeCategory.CAMILAN, 'B6', 100),
                ('R7', 'Susu', RecipeCategory.MINUMAN, 'B7', 200)]
        for kode, nama, kat, bahan, gram in menu:
            r = Recipe(code=kode, name=nama, category=kat, servings=1,
                       meal_kind='komponen')
            s.add(r)
            s.flush()
            s.add(RecipeIngredient(recipe_id=r.id, ingredient_id=idb[bahan],
                                   name=nama, quantity=gram, unit='g'))
        s.commit()
        yield s


PROFIL = dict(daily_budget=150_000, region='Kabupaten Madiun', meals_per_day=2,
              meal_slots=['makan_siang', 'makan_malam'], include_susu=True,
              goal='rendah-lemak',
              members=[dict(name='Budi', age=30, gender='laki-laki',
                            weight_kg=65, height_cm=170,
                            activity_level='sedang', allergies=[])])


def _menu_hewani(db, monkeypatch, batas):
    monkeypatch.setattr(recommender, 'BATAS_LEMAK_PCT', batas)
    r = recommender.rekomendasi_keluarga(db, ProfilKeluargaIn(**PROFIL))
    return {p['nama_menu'] for w in r.get('waktu_makan', []) for p in w['paket']}


def test_s13b_batas_lemak_mengubah_filter(db_lemak, monkeypatch):
    ketat = _menu_hewani(db_lemak, monkeypatch, 0.30)
    longgar = _menu_hewani(db_lemak, monkeypatch, 0.34)
    assert 'Ayam Tinggi Lemak' not in ketat, 'fat 32% harus ditolak pada batas 30%'
    assert 'Ayam Rendah Lemak' in ketat
    assert 'Ayam Tinggi Lemak' in longgar, (
        'perubahan batas lemak harus benar-benar mengubah filter')


def test_s13b_batas_lemak_arah_ketat(db_lemak, monkeypatch):
    """Arah kedua: 30% -> 29% harus menolak menu yang masih lolos di 30%.

    Fixture menambahkan satu kandidat 30% energi dari lemak:
    280 kkal, 9,333 g lemak -> 9,333*9/280 = 30,0%.
    """
    from datetime import date

    from app.models.catalog import Ingredient, NutritionFact
    from app.models.enums import IngredientCategory, MbgSlot
    from app.models.price import Price
    from app.models.enums import PriceSourceType, PriceStatus
    from app.models.recipe import Recipe, RecipeIngredient

    ins = Ingredient(code='B8', name='Ayam Batas Tiga Puluh',
                     category=IngredientCategory.PROTEIN, unit='kg',
                     mbg_slot=MbgSlot.HEWANI, allergens=[])
    db_lemak.add(ins)
    db_lemak.flush()
    db_lemak.add(NutritionFact(ingredient_id=ins.id, calories=280, protein=25,
                               carbs=20, fat=9.333, fiber=1, bdd_percent=100,
                               calcium_mg=50, iron_mg=2, vitamin_a_mcg=100,
                               vitamin_c_mg=5, sugar_g=0, sodium_mg=10))
    db_lemak.add(Price(ingredient_id=ins.id, price=30000, unit='kg',
                       recorded_date=date(2026, 12, 9),
                       source_type=PriceSourceType.MANUAL, source='uji',
                       status=PriceStatus.APPROVED))
    r = Recipe(code='R8', name='Ayam Batas Tiga Puluh',
               category=__import__('app.models.enums', fromlist=['RecipeCategory'])
               .RecipeCategory.LAUK, servings=1, meal_kind='komponen')
    db_lemak.add(r)
    db_lemak.flush()
    db_lemak.add(RecipeIngredient(recipe_id=r.id, ingredient_id=ins.id,
                                  name='Ayam Batas Tiga Puluh', quantity=100,
                                  unit='g'))
    db_lemak.commit()

    batas_30 = _menu_hewani(db_lemak, monkeypatch, 0.30)
    batas_29 = _menu_hewani(db_lemak, monkeypatch, 0.29)
    assert 'Ayam Batas Tiga Puluh' in batas_30, 'tepat 30,0% harus lolos di batas 30%'
    assert 'Ayam Batas Tiga Puluh' not in batas_29, (
        'batas 29% harus menolak menu 30,0%')


def test_s13b_batas_lemak_arah_longgar_dan_ketat_dari_baseline(db_lemak, monkeypatch):
    assert recommender.BATAS_LEMAK_PCT == 0.30
    batas_30 = _menu_hewani(db_lemak, monkeypatch, 0.30)
    batas_34 = _menu_hewani(db_lemak, monkeypatch, 0.34)
    assert 'Ayam Tinggi Lemak' in batas_34
    assert 'Ayam Tinggi Lemak' not in batas_30
