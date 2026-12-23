"""Stage 4B.2 — koreksi faktor belanja keluarga (faktor sekali)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import sessionmaker

# Isolasi impor: bila modul ini dijalankan lebih dulu, app.db.session tidak
# boleh jatuh ke database pengembangan.
os.environ.setdefault('DATABASE_URL',
                      'sqlite:////tmp/opencode/nv_test_belanja_4b2_import.db')
os.environ.setdefault('ENVIRONMENT', 'development')
os.environ.setdefault('SEED_DEMO_ACCOUNTS', '0')

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db.session import Base  # noqa: E402
from app.models.catalog import (  # noqa: E402
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact, Region,
    SeasonalAvailability,
)
from app.models.content import FoodSafetyInfo  # noqa: E402
from app.models.enums import RecipeCategory  # noqa: E402
from app.models.planning import SystemConfig  # noqa: E402
from app.models.price import Price, PriceHistory  # noqa: E402
from app.models.recipe import (  # noqa: E402
    Recipe, RecipeIngredient, RecipeNutrition, recipe_food_safety,
)
from app.models.standard import AnthropometryStandard, NutritionStandard  # noqa: E402
from app.schemas.recommendation import DaftarBelanja, ProfilKeluargaIn  # noqa: E402
from app.services import engine_data, nutrition_core as core, recommender  # noqa: E402
from app.services.dataset_import import impor_teks  # noqa: E402
from app.services.engine_data import hitung_gizi_semua_menu  # noqa: E402
from scripts.import_nutrivillage_dataset import BAWAAN, muat  # noqa: E402

TABEL = [Region, Ingredient, IngredientAllergen, NutritionFact, Price, PriceHistory,
         Recipe, RecipeIngredient,
         RecipeNutrition, SeasonalAvailability, LocalAvailability,
         NutritionStandard, AnthropometryStandard, SystemConfig,
         FoodSafetyInfo, recipe_food_safety]


@pytest.fixture(scope='module')
def db():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(
        engine,
        tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL],
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        laporan = impor_teks(session, muat(BAWAAN), region_nama='Kabupaten Madiun')
        assert not laporan['error'], laporan['error'][:5]
        hitung_gizi_semua_menu(session)
        yield session


KELUARGA_5 = {
    'daily_budget': 100_000, 'region': 'Kabupaten Madiun', 'meals_per_day': 3,
    'include_susu': True, 'members': [
        {'name': 'Raka', 'age': 2, 'gender': 'laki-laki', 'weight_kg': 12,
         'height_cm': 85},
        {'name': 'Nadia', 'age': 8, 'gender': 'perempuan', 'weight_kg': 24,
         'height_cm': 122},
        {'name': 'Budi', 'age': 35, 'gender': 'laki-laki', 'weight_kg': 65,
         'height_cm': 170},
        {'name': 'Sari', 'age': 32, 'gender': 'perempuan', 'weight_kg': 55,
         'height_cm': 158},
        {'name': 'Mbah Sri', 'age': 65, 'gender': 'perempuan', 'weight_kg': 53,
         'height_cm': 157, 'activity_level': 'rendah'},
    ]}

PROFIL_A = {'meal_slots': ['sarapan', 'makan_malam'], 'meals_per_day': 2}
PROFIL_B = {'meal_slots': ['sarapan', 'makan_malam',
                           'selingan_pagi', 'selingan_sore'],
            'meals_per_day': 4}
PROFIL_C = {'meal_slots': ['sarapan', 'selingan_pagi', 'makan_siang',
                           'selingan_sore', 'makan_malam'],
            'meals_per_day': 5}

# Menu identik: utama = menu 31 (Nasi Putih) + 39 (Ikan Mas Goreng),
# selingan = menu 56 (Susu Sapi Segar 125 ml).
MAIN = (31, 39)
SNACK = (56,)


def _rencana(pola: str) -> dict:
    sesi = {
        'A': [MAIN, MAIN],
        'B': [MAIN, MAIN, SNACK, SNACK],
        'C': [MAIN, MAIN, MAIN, SNACK, SNACK],
    }[pola]
    return {
        'waktu_makan': [
            {'paket': [{'recipe_id': rid} for rid in paket]}
            for paket in sesi
        ],
        'selingan': [],
    }


def _rows(belanja: DaftarBelanja) -> dict[str, tuple[float, int]]:
    return {r.nama_bahan: (r.gram, r.biaya) for r in belanja.baris}


@pytest.mark.parametrize('pola, extra, n_utama, n_selingan, expected, total', [
    ('A', PROFIL_A, 2, 0, {
        'Beras giling, mentah': (642.0, 8325),
        'Ikan mas, segar': (642.0, 22470),
        'Minyak kelapa sawit': (51.4, 950),
    }, 31745),
    ('B', PROFIL_B, 2, 2, {
        'Beras giling, mentah': (642.0, 8325),
        'Ikan mas, segar': (642.0, 22470),
        'Minyak kelapa sawit': (51.4, 950),
        'Susu sapi, segar': (802.5, 9745),
    }, 41490),
    ('C', PROFIL_C, 3, 2, {
        'Beras giling, mentah': (963.0, 12487),
        'Ikan mas, segar': (963.0, 33705),
        'Minyak kelapa sawit': (77.0, 1425),
        'Susu sapi, segar': (802.5, 9745),
    }, 57362),
])
def test_tiga_pola_menu_identik_faktor_sekali(db, pola, extra, n_utama,
                                              n_selingan, expected, total):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, **extra})
    snap = engine_data.bangun_snapshot(db, profil.region)
    info = core.target_keluarga(snap, profil)
    assert info['faktor'] == pytest.approx(3.21)
    assert info['n_utama'] == n_utama
    assert info['n_selingan'] == n_selingan

    belanja = recommender.belanja_keluarga(db, profil, _rencana(pola))
    assert belanja.faktor_porsi == round(info['faktor'], 2) == 3.21
    rows = _rows(belanja)
    assert set(rows) == set(expected)
    for nama, (gram, biaya) in expected.items():
        assert rows[nama][0] == pytest.approx(gram, abs=0.1), nama
        assert rows[nama][1] == biaya, nama
    assert belanja.total_biaya == total
    assert DaftarBelanja.model_validate(belanja.model_dump()).faktor_porsi == 3.21


def test_n_utama_dan_n_selingan_tidak_mengalikan_kuantitas(db, monkeypatch):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, **PROFIL_A})
    snap = engine_data.bangun_snapshot(db, profil.region)
    info = core.target_keluarga(snap, profil)
    asli = recommender.belanja_keluarga(db, profil, _rencana('A'))

    info_palsu = {**info, 'n_utama': 7, 'n_selingan': 4}
    monkeypatch.setattr(core, 'target_keluarga', lambda *a, **k: info_palsu)
    palsu = recommender.belanja_keluarga(db, profil, _rencana('A'))
    assert _rows(palsu) == _rows(asli)
    assert palsu.total_biaya == asli.total_biaya
    assert palsu.faktor_porsi == 3.21


@pytest.mark.parametrize('menu_id, nama, expected_gram, expected_biaya', [
    (39, 'Ikan mas, segar', 642.0, 22470),   # BDD 80%
    (48, 'Kangkung', 1070.0, 5350),          # BDD 60%
    (31, 'Beras giling, mentah', 642.0, 8325),  # BDD 100%
])
def test_bdd_80_60_100_setelah_faktor(db, menu_id, nama, expected_gram,
                                      expected_biaya):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, **PROFIL_A})
    rencana = {'waktu_makan': [
        {'paket': [{'recipe_id': menu_id}]},
        {'paket': [{'recipe_id': menu_id}]},
    ], 'selingan': []}
    belanja = recommender.belanja_keluarga(db, profil, rencana)
    rows = _rows(belanja)
    assert rows[nama][0] == pytest.approx(expected_gram, abs=0.1)
    assert rows[nama][1] == expected_biaya


def test_resep_servings_lebih_dari_satu(db):
    beras = db.query(Ingredient).filter(Ingredient.name.like('Beras%')).first()
    assert beras is not None
    resep = Recipe(code='uji-belanja-porsi-empat', name='Uji resep 4 porsi',
                   category=RecipeCategory.MAKANAN_UTAMA, servings=4,
                   meal_kind='komponen')
    db.add(resep)
    db.flush()
    ri = RecipeIngredient(recipe_id=resep.id, ingredient_id=beras.id,
                          name=beras.name, quantity=400, unit='g')
    db.add(ri)
    db.flush()
    try:
        snap = engine_data.bangun_snapshot(db, 'Kabupaten Madiun')
        menu = snap['menu'][str(resep.id)]
        assert menu['porsi_resep'] == 4
        assert menu['komposisi'][0]['gram'] == pytest.approx(100.0)
        profil = ProfilKeluargaIn(**{**KELUARGA_5, **PROFIL_A})
        rencana = {'waktu_makan': [
            {'paket': [{'recipe_id': resep.id}]},
            {'paket': [{'recipe_id': resep.id}]},
        ], 'selingan': []}
        belanja = recommender.belanja_keluarga(db, profil, rencana)
        rows = _rows(belanja)
        # 2 sesi x 100 g per porsi x faktor 3.21 = 642 g, bukan dikali servings.
        assert rows['Beras giling, mentah'][0] == pytest.approx(642.0, abs=0.1)
        assert rows['Beras giling, mentah'][1] == 8325
    finally:
        db.query(RecipeIngredient).filter(RecipeIngredient.recipe_id == resep.id).delete()
        db.query(Recipe).filter(Recipe.id == resep.id).delete()
        db.flush()
        db.expire_all()


def test_selingan_dalam_waktu_makan_tidak_duplikasi(db):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, **PROFIL_B})
    rencana = _rencana('B')
    assert rencana['selingan'] == []
    assert sum(1 for w in rencana['waktu_makan']
               if [p['recipe_id'] for p in w['paket']] == [56]) == 2
    belanja = recommender.belanja_keluarga(db, profil, rencana)
    susu = [r for r in belanja.baris if r.nama_bahan == 'Susu sapi, segar']
    assert len(susu) == 1
    assert susu[0].gram == pytest.approx(802.5, abs=0.1)
    assert susu[0].biaya == 9745
    assert belanja.total_biaya == 41490


def test_sesi_kosong_tidak_menambah_bahan(db):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, **PROFIL_A})
    penuh = recommender.belanja_keluarga(db, profil, _rencana('A'))
    kosong = recommender.belanja_keluarga(db, profil, {
        'waktu_makan': [
            {'paket': [{'recipe_id': 31}, {'recipe_id': 39}]},
            {'paket': []},
        ],
        'selingan': [],
    })
    satu = recommender.belanja_keluarga(db, profil, {
        'waktu_makan': [{'paket': [{'recipe_id': 31}, {'recipe_id': 39}]}],
        'selingan': [],
    })
    assert _rows(kosong) == _rows(satu)
    assert kosong.total_biaya == satu.total_biaya
    assert kosong.total_biaya < penuh.total_biaya


@pytest.mark.parametrize('pola, extra', [
    ('A', PROFIL_A), ('B', PROFIL_B), ('C', PROFIL_C),
])
def test_konsistensi_biaya_belanja_dengan_rekomendasi(db, pola, extra):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, **extra})
    rencana = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert rencana['status'] == 'ok', (pola, rencana.get('alasan'))
    belanja = recommender.belanja_keluarga(db, profil, rencana)
    assert belanja.total_biaya > 0
    selisih = abs(belanja.total_biaya - rencana['total_biaya_harian'])
    assert selisih <= 25, (pola, belanja.total_biaya,
                           rencana['total_biaya_harian'])
    assert 0.99 <= belanja.total_biaya / rencana['total_biaya_harian'] <= 1.01
