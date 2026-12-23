"""Integrasi Stage 4B.1: alokasi energi/anggaran, status, dan sesi kosong."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db.session import Base  # noqa: E402
from app.models.catalog import (  # noqa: E402
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact, Region,
    SeasonalAvailability,
)
from app.models.content import FoodSafetyInfo  # noqa: E402
from app.models.planning import SystemConfig  # noqa: E402
from app.models.price import Price, PriceHistory  # noqa: E402
from app.models.recipe import (  # noqa: E402
    Recipe, RecipeIngredient, RecipeNutrition, recipe_food_safety,
)
from app.models.standard import AnthropometryStandard, NutritionStandard  # noqa: E402
from app.schemas.profile import FamilyProfileIn  # noqa: E402
from app.schemas.recommendation import (  # noqa: E402
    ProfilKeluargaIn, RencanaKeluarga, RekomendasiRespons,
)
from app.services import engine_data, nutrition_core as core, recommender  # noqa: E402
from app.services.dataset_import import impor_teks  # noqa: E402
from app.services.engine_data import hitung_gizi_semua_menu  # noqa: E402
from scripts.import_nutrivillage_dataset import BAWAAN, muat  # noqa: E402

TABEL = [Region, Ingredient, IngredientAllergen, NutritionFact, Price, PriceHistory,
         Recipe, RecipeIngredient,
         RecipeNutrition, SeasonalAvailability, LocalAvailability,
         NutritionStandard, AnthropometryStandard, SystemConfig,
         FoodSafetyInfo, recipe_food_safety]

ENERGI = 2430.0
ANGGARAN = 50_000
FAKTOR = 0.917
UTAMA = ('sarapan', 'makan_siang', 'makan_malam')
SELINGAN = ('selingan_pagi', 'selingan_sore')
SUBSET_SELINGAN = ((), ('selingan_pagi',), ('selingan_sore',),
                   ('selingan_pagi', 'selingan_sore'))

#: Total kombinasi valid: 3 kombinasi 2 utama + 1 kombinasi 3 utama,
#: masing-masing dikali 4 subset selingan = 16.
MAIN_COMBOS = (
    ('sarapan', 'makan_siang'),
    ('sarapan', 'makan_malam'),
    ('makan_siang', 'makan_malam'),
    ('sarapan', 'makan_siang', 'makan_malam'),
)

EXPECTED = {
    ('sarapan', 'makan_siang'): {
        'sarapan': (0.363636, 18182), 'makan_siang': (0.636364, 31818),
    },
    ('sarapan', 'selingan_pagi', 'makan_siang'): {
        'sarapan': (0.309091, 15455), 'selingan_pagi': (0.15, 7500),
        'makan_siang': (0.540909, 27045),
    },
    ('sarapan', 'makan_siang', 'selingan_sore'): {
        'sarapan': (0.309091, 15455), 'makan_siang': (0.540909, 27045),
        'selingan_sore': (0.15, 7500),
    },
    ('sarapan', 'selingan_pagi', 'makan_siang', 'selingan_sore'): {
        'sarapan': (0.266667, 13333), 'selingan_pagi': (0.133333, 6667),
        'makan_siang': (0.466667, 23333), 'selingan_sore': (0.133333, 6667),
    },
    ('sarapan', 'makan_malam'): {
        'sarapan': (0.444444, 22222), 'makan_malam': (0.555556, 27778),
    },
    ('sarapan', 'selingan_pagi', 'makan_malam'): {
        'sarapan': (0.377778, 18889), 'selingan_pagi': (0.15, 7500),
        'makan_malam': (0.472222, 23611),
    },
    ('sarapan', 'selingan_sore', 'makan_malam'): {
        'sarapan': (0.377778, 18889), 'selingan_sore': (0.15, 7500),
        'makan_malam': (0.472222, 23611),
    },
    ('sarapan', 'selingan_pagi', 'selingan_sore', 'makan_malam'): {
        'sarapan': (0.311111, 15556), 'selingan_pagi': (0.15, 7500),
        'selingan_sore': (0.15, 7500), 'makan_malam': (0.388889, 19444),
    },
    ('makan_siang', 'makan_malam'): {
        'makan_siang': (0.583333, 29167), 'makan_malam': (0.416667, 20833),
    },
    ('selingan_pagi', 'makan_siang', 'makan_malam'): {
        'selingan_pagi': (0.142857, 7143), 'makan_siang': (0.5, 25000),
        'makan_malam': (0.357143, 17857),
    },
    ('makan_siang', 'selingan_sore', 'makan_malam'): {
        'makan_siang': (0.5, 25000), 'selingan_sore': (0.142857, 7143),
        'makan_malam': (0.357143, 17857),
    },
    ('selingan_pagi', 'makan_siang', 'selingan_sore', 'makan_malam'): {
        'selingan_pagi': (0.125, 6250), 'makan_siang': (0.4375, 21875),
        'selingan_sore': (0.125, 6250), 'makan_malam': (0.3125, 15625),
    },
    UTAMA: {
        'sarapan': (0.25, 12500), 'makan_siang': (0.4375, 21875),
        'makan_malam': (0.3125, 15625),
    },
    ('sarapan', 'selingan_pagi', 'makan_siang', 'makan_malam'): {
        'sarapan': (0.222222, 11111), 'selingan_pagi': (0.111111, 5556),
        'makan_siang': (0.388889, 19444), 'makan_malam': (0.277778, 13889),
    },
    ('sarapan', 'makan_siang', 'selingan_sore', 'makan_malam'): {
        'sarapan': (0.222222, 11111), 'makan_siang': (0.388889, 19444),
        'selingan_sore': (0.111111, 5556), 'makan_malam': (0.277778, 13889),
    },
    ('sarapan', 'selingan_pagi', 'makan_siang', 'selingan_sore', 'makan_malam'): {
        'sarapan': (0.2, 10000), 'selingan_pagi': (0.1, 5000),
        'makan_siang': (0.35, 17500), 'selingan_sore': (0.1, 5000),
        'makan_malam': (0.25, 12500),
    },
}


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

KELUARGA_SATU = {
    'daily_budget': 100_000, 'region': 'Kabupaten Madiun', 'meals_per_day': 3,
    'include_susu': True, 'members': [
        {'name': 'Budi', 'age': 35, 'gender': 'laki-laki', 'weight_kg': 65,
         'height_cm': 170},
    ]}


def _semua_kombinasi():
    for utama in MAIN_COMBOS:
        for selingan in SUBSET_SELINGAN:
            slots = core.hitung_sesi(set(utama) | set(selingan))['slots']
            yield tuple(slots)


def _hitung_alokasi(slots):
    share_energi = core.alokasi_sesi(slots, core.BOBOT_ENERGI_SESI)
    share_anggaran = core.alokasi_sesi(slots, core.BOBOT_ANGGARAN_SESI)
    budget = core.alokasi_anggaran_rupiah(ANGGARAN, share_anggaran)
    return share_energi, share_anggaran, budget


def _paket_uji(biaya=10000.0, kalori=500.0, protein=20.0,
               menu_id='9001', nama='Paket Uji', slot='pokok'):
    return {
        'slot': slot, 'menu_id': menu_id, 'kode': '', 'nama_menu': nama,
        'menutup': list(core.SLOT_URUTAN), 'biaya': biaya, 'kalori': kalori,
        'protein': protein, 'kalsium_mg': 200, 'besi_mg': 3.0,
        'vitamin_a_mcg': 300, 'vitamin_c_mg': 15, 'gula_g': 5.0,
        'natrium_mg': 300, 'alergen': [],
        'skor': {'N': 0.7, 'A': 0.8, 'M': 0.6, 'L': 0.7, 'SAW': 0.7},
    }


# --------------------------------------------------------------- 16 pola
def test_matriks_16_kombinasi_alokasi_dan_rupiah():
    assert len(list(_semua_kombinasi())) == 16
    for slots in _semua_kombinasi():
        se, sa, budget = _hitung_alokasi(slots)
        assert list(se) == list(slots) == list(sa) == list(budget)
        assert sum(se.values()) == pytest.approx(1.0, abs=1e-9)
        assert sum(sa.values()) == pytest.approx(1.0, abs=1e-9)
        assert sum(ENERGI * se[s] for s in slots) == pytest.approx(ENERGI, abs=1e-6)
        assert sum(budget.values()) == ANGGARAN
        assert all(type(v) is int for v in budget.values())
        assert set(EXPECTED[slots]) == set(slots)
        for s in slots:
            share_exp, budget_exp = EXPECTED[slots][s]
            assert se[s] == pytest.approx(share_exp, abs=1e-6)
            assert sa[s] == pytest.approx(share_exp, abs=1e-6)
            assert budget[s] == budget_exp
            assert budget[s] / FAKTOR == pytest.approx(budget_exp / FAKTOR, abs=1e-9)
            if s in SELINGAN:
                assert se[s] <= core.CAP_SELINGAN_SESI + 1e-9
                assert sa[s] <= core.CAP_SELINGAN_SESI + 1e-9


def test_alokasi_energi_dan_anggaran_independen(monkeypatch):
    slots = ('sarapan', 'selingan_pagi', 'makan_malam')
    asli_e = core.BOBOT_ENERGI_SESI
    asli_a = core.BOBOT_ANGGARAN_SESI
    _, sa_asli, _ = _hitung_alokasi(slots)
    se_asli, _, _ = _hitung_alokasi(slots)

    monkeypatch.setattr(core, 'BOBOT_ENERGI_SESI',
                        {**asli_e, 'sarapan': 0.60, 'makan_malam': 0.30})
    se_baru, sa_baru, _ = _hitung_alokasi(slots)
    assert se_baru != se_asli
    assert sa_baru == pytest.approx(sa_asli)

    monkeypatch.setattr(core, 'BOBOT_ENERGI_SESI', asli_e)
    monkeypatch.setattr(core, 'BOBOT_ANGGARAN_SESI',
                        {**asli_a, 'sarapan': 0.60, 'makan_malam': 0.30})
    se_kedua, sa_kedua, _ = _hitung_alokasi(slots)
    assert se_kedua == pytest.approx(se_asli)
    assert sa_kedua != sa_asli


@pytest.mark.parametrize('slots', list(_semua_kombinasi()))
def test_mesin_16_kombinasi_mengisi_alokasi(db, slots):
    data = {
        **KELUARGA_SATU,
        'daily_budget': 150_000,
        'meals_per_day': len(slots),
        'meal_slots': list(slots),
    }
    profil = ProfilKeluargaIn(**data)
    snapshot = engine_data.bangun_snapshot(db, profil.region)
    info = core.target_keluarga(snapshot, profil)
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert [w['slot'] for w in hasil['waktu_makan']] == list(slots)
    by_slot = {w['slot']: w for w in hasil['waktu_makan']}
    se = core.alokasi_sesi(slots, core.BOBOT_ENERGI_SESI)
    sa = core.alokasi_sesi(slots, core.BOBOT_ANGGARAN_SESI)
    bt = core.alokasi_anggaran_rupiah(profil.daily_budget, sa)
    assert sum(w['share_energi'] for w in by_slot.values()) == pytest.approx(1.0)
    assert sum(w['share_anggaran'] for w in by_slot.values()) == pytest.approx(1.0)
    assert sum(w['budget_target_slot'] for w in by_slot.values()) == 150_000
    assert sum(w['target_energi_kcal'] for w in by_slot.values()) == pytest.approx(
        info['energi'], abs=1e-6)
    for s in slots:
        w = by_slot[s]
        assert w['share_energi'] == pytest.approx(se[s])
        assert w['share_anggaran'] == pytest.approx(sa[s])
        assert w['budget_target_slot'] == bt[s]
        assert type(w['budget_target_slot']) is int
        assert w['anggaran_per_porsi'] == pytest.approx(bt[s] / info['faktor'])
        if s in SELINGAN:
            assert w['share_energi'] <= core.CAP_SELINGAN_SESI + 1e-9
    RencanaKeluarga(**hasil)


# ---------------------------------------------------------- validasi faktor
@pytest.mark.parametrize('nilai', [None, 0, 0.0, -0.5, float('nan'),
                                   float('inf'), float('-inf'), '0.9', True])
def test_validasi_faktor_menolak_nilai_tidak_valid(nilai):
    with pytest.raises(ValueError, match='faktor'):
        core.validasi_faktor(nilai)


def test_validasi_faktor_menerima_nilai_valid():
    assert core.validasi_faktor(0.917) == 0.917
    assert core.validasi_faktor(2) == 2.0


@pytest.mark.parametrize('nilai', [None, 0, -0.5, float('nan'), float('inf')])
def test_target_waktu_tanpa_fallback_faktor(nilai):
    with pytest.raises(ValueError, match='faktor'):
        recommender._target_waktu(
            {'energi': 2430.0, 'protein': 65.0, 'mikro': {}, 'faktor': nilai},
            0.25)


def test_target_keluarga_menolak_faktor_nol_dan_nan(db, monkeypatch):
    profil = ProfilKeluargaIn(**KELUARGA_SATU)
    snapshot = engine_data.bangun_snapshot(db, profil.region)
    asli = core.target_anggota

    for faktor in (0, -1, float('nan'), None):
        def palsu(snapshot_, anggota, _f=faktor):
            baris = asli(snapshot_, anggota)
            return {**baris, 'faktor_porsi': _f}

        monkeypatch.setattr(core, 'target_anggota', palsu)
        with pytest.raises(ValueError, match='faktor'):
            core.target_keluarga(snapshot, profil)


# ---------------------------------------------------------- daily_budget
@pytest.mark.parametrize('nilai, valid', [
    (50000, True), (50000.0, True), ('50000', True),
    (50000.5, False), (-1, False), (0, False), (True, False), (False, False),
    (float('nan'), False), (float('inf'), False),
])
def test_daily_budget_keluarga_integral_tanpa_pembulatan(nilai, valid):
    data = {**KELUARGA_SATU, 'daily_budget': nilai}
    if valid:
        profil = ProfilKeluargaIn(**data)
        assert profil.daily_budget == 50000.0
    else:
        with pytest.raises(ValidationError):
            ProfilKeluargaIn(**data)


def test_daily_budget_profil_tersimpan_juga_integral():
    data = {
        'daily_budget': 50000.5, 'region': 'Kabupaten Madiun',
        'members': [{'name': 'Budi', 'age': 35, 'gender': 'laki-laki',
                     'weight_kg': 65, 'height_cm': 170}],
    }
    with pytest.raises(ValidationError):
        FamilyProfileIn(**data)
    data['daily_budget'] = 50000.0
    assert FamilyProfileIn(**data).daily_budget == 50000.0


# ---------------------------------------------------------- integrasi mesin
def test_fields_alokasi_dan_basis_sekali_faktor(db):
    profil = ProfilKeluargaIn(**KELUARGA_5)
    snapshot = engine_data.bangun_snapshot(db, profil.region)
    info = core.target_keluarga(snapshot, profil)
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    assert len(hasil['waktu_makan']) == 3
    assert sum(w['budget_target_slot'] for w in hasil['waktu_makan']) == 100_000
    assert sum(w['target_energi_kcal'] for w in hasil['waktu_makan']) == pytest.approx(
        info['energi'], abs=1e-6)
    total_actual = 0
    for w in hasil['waktu_makan']:
        assert w['status_kandidat_slot'] == 'terpilih'
        assert w['ringkas'] is not None
        assert w['anggaran_per_porsi'] == pytest.approx(
            w['budget_target_slot'] / info['faktor'])
        assert w['target_kcal'] == pytest.approx(
            w['target_energi_kcal'] / info['faktor'], abs=0.1)
        assert w['target_protein'] == pytest.approx(
            info['protein'] * w['share_energi'] / info['faktor'], abs=0.02)
        assert w['aktual_energi_kcal'] == pytest.approx(
            round(w['ringkas']['total_kcal'] * info['faktor'], 2))
        assert w['actual_cost_slot'] == int(round(
            w['ringkas']['total_biaya'] * info['faktor']))
        assert w['remaining_budget_slot'] == (
            w['budget_target_slot'] - w['actual_cost_slot'])
        assert w['status_anggaran_slot'] == (
            'dalam_anggaran' if w['actual_cost_slot'] <= w['budget_target_slot']
            else 'melebihi_anggaran')
        total_actual += w['actual_cost_slot']
    assert hasil['total_biaya_harian'] == total_actual
    hasil_schema = RencanaKeluarga(**hasil)
    RekomendasiRespons(keluarga=hasil_schema)
    assert hasil['selingan'] == []


def test_status_gabungan_energi_dan_anggaran(db, monkeypatch):
    data = {**KELUARGA_SATU, 'meals_per_day': 2,
            'meal_slots': ['sarapan', 'makan_malam']}
    panggilan = {'n': 0}

    def fake_paket(layak, slots, anggaran, tk, tp, mikro, bobot, mode,
                   preferences, dipakai):
        panggilan['n'] += 1
        if panggilan['n'] == 1:
            return [_paket_uji(biaya=anggaran * 1.5, kalori=tk * 1.1,
                               menu_id='9001')], {'slot_ditinggalkan': []}, ()
        return [_paket_uji(biaya=anggaran * 0.5, kalori=tk * 0.1,
                           menu_id='9002')], {'slot_ditinggalkan': []}, ()

    monkeypatch.setattr(recommender, '_paket_dengan_cadangan', fake_paket)
    profil = ProfilKeluargaIn(**data)
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    pertama, kedua = hasil['waktu_makan']
    assert pertama['status_energi_slot'] == 'terpenuhi'
    assert pertama['shortfall_energi_kcal'] == 0.0
    assert pertama['status_anggaran_slot'] == 'melebihi_anggaran'
    assert pertama['remaining_budget_slot'] < 0
    assert kedua['status_anggaran_slot'] == 'dalam_anggaran'
    assert kedua['remaining_budget_slot'] > 0
    assert kedua['status_energi_slot'] == 'tidak_terpenuhi'
    assert kedua['shortfall_energi_kcal'] == pytest.approx(
        kedua['target_energi_kcal'] - kedua['aktual_energi_kcal'], abs=0.01)
    RencanaKeluarga(**hasil)


def test_patuh_anggaran_terpisah_dari_status_infeasible(db, monkeypatch):
    panggilan = {'n': 0}

    def fake_paket(layak, slots, anggaran, tk, tp, mikro, bobot, mode,
                   preferences, dipakai):
        panggilan['n'] += 1
        if panggilan['n'] == 1:
            return [_paket_uji(biaya=anggaran * 0.5, kalori=tk * 1.1,
                               menu_id='9001')], {'slot_ditinggalkan': []}, ()
        return [], {'alasan': 'tidak ada kandidat', 'slot_ditinggalkan': []}, ()

    monkeypatch.setattr(recommender, '_paket_dengan_cadangan', fake_paket)
    profil = ProfilKeluargaIn(**{
        **KELUARGA_SATU, 'meals_per_day': 2,
        'meal_slots': ['sarapan', 'makan_malam']})
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'infeasible'
    assert hasil['patuh_anggaran'] is False
    pertama, gagal = hasil['waktu_makan']
    assert pertama['status_kandidat_slot'] == 'terpilih'
    assert hasil['total_biaya_harian'] == pertama['actual_cost_slot']
    assert gagal['slot'] == 'makan_malam'
    assert gagal['status_kandidat_slot'] == 'tidak_ada_kandidat'
    assert gagal['status_anggaran_slot'] == 'tidak_dievaluasi'
    assert gagal['status_energi_slot'] == 'tidak_dievaluasi'
    assert gagal['paket'] == [] and gagal['ringkas'] is None
    assert gagal['actual_cost_slot'] is None
    assert gagal['remaining_budget_slot'] is None
    assert sum(w['share_energi'] for w in hasil['waktu_makan']) == pytest.approx(1.0)
    assert sum(w['budget_target_slot'] for w in hasil['waktu_makan']) == 100_000
    RencanaKeluarga(**hasil)


def test_anggaran_tidak_cukup_semua_slot_utama_terwakili(db):
    profil = ProfilKeluargaIn(**{**KELUARGA_SATU, 'daily_budget': 15_000})
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'infeasible'
    assert hasil['patuh_anggaran'] is False
    assert [w['slot'] for w in hasil['waktu_makan']] == list(UTAMA)
    assert sum(w['budget_target_slot'] for w in hasil['waktu_makan']) == 15_000
    for w in hasil['waktu_makan']:
        if w['status_kandidat_slot'] != 'terpilih':
            assert w['status_kandidat_slot'] in (
                'tidak_ada_kandidat', 'tidak_ada_kandidat_terjangkau')
            assert w['paket'] == [] and w['ringkas'] is None
            assert w['status_anggaran_slot'] == 'tidak_dievaluasi'
            assert w['status_energi_slot'] == 'tidak_dievaluasi'
            assert w['aktual_energi_kcal'] is None
            assert w['shortfall_energi_kcal'] is None
            assert w['actual_cost_slot'] is None
            assert w['remaining_budget_slot'] is None
    assert hasil['alasan']
    assert hasil['minimum_dibutuhkan'] is not None
    RencanaKeluarga(**hasil)


def test_tidak_ada_kandidat_semua_sesi_kosong_direpresentasikan(db, monkeypatch):
    monkeypatch.setattr(core, 'saring', lambda *a, **k: [])
    profil = ProfilKeluargaIn(**KELUARGA_SATU)
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'infeasible'
    assert hasil['patuh_anggaran'] is False
    assert [w['slot'] for w in hasil['waktu_makan']] == list(UTAMA)
    for w in hasil['waktu_makan']:
        assert w['status_kandidat_slot'] == 'tidak_ada_kandidat'
        assert w['paket'] == [] and w['ringkas'] is None
        assert w['status_anggaran_slot'] == 'tidak_dievaluasi'
        assert w['status_energi_slot'] == 'tidak_dievaluasi'
        assert w['share_energi'] > 0 and w['budget_target_slot'] > 0
    assert sum(w['budget_target_slot'] for w in hasil['waktu_makan']) == 100_000
    RencanaKeluarga(**hasil)


def test_selingan_tidak_terjangkau_tidak_dipaksakan():
    layak = [{
        'menu_id': '1', 'nama_menu': 'Camilan Mahal', 'tipe': 'komponen',
        'kategori': 'Camilan', 'slot': ('buah',), 'kalori': 100.0,
        'protein': 1.0, 'kalsium_mg': 10.0, 'besi_mg': 1.0,
        'vitamin_a_mcg': 10.0, 'vitamin_c_mg': 10.0, 'biaya': 100_000.0,
        'gula_g': 1.0, 'natrium_mg': 1.0, 'skor_musim': 0.5,
        'skor_lokal': 0.5, 'alergen': (),
    }]
    paket, catatan = recommender._rakit_selingan(
        layak, 5000.0, 300.0, 20.0, {}, {'N': .4, 'A': .3, 'M': .15, 'L': .15},
        (), set())
    assert paket == []
    assert catatan.get('lewati') is True
    assert catatan.get('tidak_terjangkau') is True


def test_kalori_null_tidak_dikonsumsi_sebagai_nol(db, monkeypatch):
    asli = engine_data.bangun_snapshot

    def snapshot_palsu(db_, region=None):
        snap = asli(db_, region)
        menu_baru = {}
        for kunci, menu in snap['menu'].items():
            m = dict(menu)
            m['kalori'] = 0.0
            m['gizi_tidak_tersedia'] = tuple(sorted(
                set(m.get('gizi_tidak_tersedia', ())) | {'kalori'}))
            menu_baru[kunci] = m
        return {**snap, 'menu': menu_baru}

    def fake_paket(layak, slots, anggaran, tk, tp, mikro, bobot, mode,
                   preferences, dipakai):
        m = layak[0]
        return [_paket_uji(biaya=min(anggaran * 0.5, 10000.0),
                           kalori=m['kalori'], protein=m['protein'],
                           menu_id=m['menu_id'], nama=m['nama_menu'],
                           slot=m['slot'][0] if m['slot'] else 'pokok')], {
            'slot_ditinggalkan': []}, ()

    monkeypatch.setattr(recommender.engine_data, 'bangun_snapshot', snapshot_palsu)
    monkeypatch.setattr(recommender, '_paket_dengan_cadangan', fake_paket)
    profil = ProfilKeluargaIn(**{
        **KELUARGA_SATU, 'meals_per_day': 2,
        'meal_slots': ['sarapan', 'makan_malam']})
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    for w in hasil['waktu_makan']:
        assert w['status_kandidat_slot'] == 'terpilih'
        assert w['status_energi_slot'] == 'data_tidak_lengkap'
        assert w['aktual_energi_kcal'] is None
        assert w['shortfall_energi_kcal'] is None
        assert w['status_anggaran_slot'] == 'dalam_anggaran'
        assert w['actual_cost_slot'] is not None
        assert w['remaining_budget_slot'] is not None
        assert w['ringkas'] is not None
        assert w['ringkas']['total_kcal'] is None
        assert w['ringkas']['pct_kcal'] is None
        assert w['ringkas']['gula_pct_energi'] is None
    RencanaKeluarga(**hasil)
    RekomendasiRespons(keluarga=RencanaKeluarga(**hasil))


# ------------------------------------------------------- n_utama & belanja
@pytest.mark.parametrize('nama, extra, utama, selingan', [
    ('dua_utama_tanpa_selingan',
     {'meal_slots': ['sarapan', 'makan_malam'], 'meals_per_day': 2}, 2, 0),
    ('dua_utama_dua_selingan',
     {'meal_slots': ['sarapan', 'makan_malam', 'selingan_pagi', 'selingan_sore'],
      'meals_per_day': 4}, 2, 2),
    ('tiga_utama_dua_selingan',
     {'meal_slots': ['sarapan', 'selingan_pagi', 'makan_siang',
                     'selingan_sore', 'makan_malam'],
      'meals_per_day': 5}, 3, 2),
])
def test_n_utama_dan_dampak_belanja_keluarga(db, nama, extra, utama, selingan):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, **extra})
    snapshot = engine_data.bangun_snapshot(db, profil.region)
    info_baru = core.target_keluarga(snapshot, profil)
    assert info_baru['n_utama'] == utama, nama
    assert info_baru['n_selingan'] == selingan
    slots = core.hitung_sesi(profil.meal_slots)['slots']
    share = core.alokasi_sesi(slots, core.BOBOT_ENERGI_SESI)
    assert info_baru['andil'] == pytest.approx([share[s] for s in slots])

    rencana = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    belanja = recommender.belanja_keluarga(db, profil, rencana)
    # Stage 4B.2: faktor porsi adalah faktor ekuivalen keluarga, bukan
    # faktor keluarga dikalikan jumlah makan utama.
    assert belanja.faktor_porsi == round(info_baru['faktor'], 2)


def test_ringkasan_nutrisi_harian_terisi_untuk_rencana_layak(db):
    profil = ProfilKeluargaIn(**{
        **KELUARGA_5,
        'meals_per_day': 5,
        'meal_slots': ['sarapan', 'selingan_pagi', 'makan_siang',
                       'selingan_sore', 'makan_malam'],
    })
    snapshot = engine_data.bangun_snapshot(db, profil.region)
    info = core.target_keluarga(snapshot, profil)
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    summary = hasil.get('ringkasan_nutrisi_harian')
    assert summary is not None
    assert summary['target_energi_harian_kcal'] == pytest.approx(info['energi'])
    assert summary['target_protein_harian_g'] == pytest.approx(info['protein'])
    assert summary['status_energi'] == 'lengkap'
    assert summary['status_protein'] == 'lengkap'
    assert summary['status_karbohidrat'] == 'lengkap'
    assert summary['status_lemak'] == 'lengkap'
    assert summary['status_serat'] == 'lengkap'
    assert summary['aktual_energi_kcal'] > 0
    assert summary['persen_energi'] == pytest.approx(
        round(summary['aktual_energi_kcal'] / info['energi'] * 100, 2))
    assert summary['persen_protein'] == pytest.approx(
        round(summary['aktual_protein_g'] / info['protein'] * 100, 2))
    assert hasil['selingan'] == []
    RencanaKeluarga(**hasil)


def test_ringkasan_nutrisi_harian_none_saat_infeasible(db):
    profil = ProfilKeluargaIn(**{**KELUARGA_5, 'daily_budget': 15_000})
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'infeasible'
    assert hasil.get('ringkasan_nutrisi_harian') is None


def _profil_dua_utama(**tambahan):
    data = {
        **KELUARGA_5,
        'meals_per_day': 2,
        'meal_slots': ['sarapan', 'makan_siang'],
    }
    data.update(tambahan)
    return ProfilKeluargaIn(**data)


def test_integrasi_dua_makan_utama_tanpa_snack(db):
    profil = _profil_dua_utama()
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    assert [w['slot'] for w in hasil['waktu_makan']] == [
        'sarapan', 'makan_siang']
    summary = hasil.get('ringkasan_nutrisi_harian')
    assert summary is not None
    assert summary['status_energi'] == 'lengkap'
    assert summary['aktual_energi_kcal'] > 0
    assert len(hasil['waktu_makan']) == 2
    RencanaKeluarga(**hasil)


def test_integrasi_snack_kosong_opsional_satu(db, monkeypatch):
    def kosong(*args, **kwargs):
        return [], {
            'lewati': True, 'tidak_terjangkau': True,
            'alasan': 'tidak ada kandidat selingan yang terjangkau',
            'slot_ditinggalkan': [],
        }

    monkeypatch.setattr(recommender, '_rakit_selingan', kosong)
    profil = ProfilKeluargaIn(**{
        **KELUARGA_5,
        'meals_per_day': 3,
        'meal_slots': ['sarapan', 'makan_siang', 'selingan_pagi'],
    })
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    by_slot = {w['slot']: w for w in hasil['waktu_makan']}
    assert by_slot['selingan_pagi']['paket'] == []
    assert by_slot['selingan_pagi']['ringkas'] is None
    assert by_slot['selingan_pagi']['status_kandidat_slot'] == (
        'tidak_ada_kandidat_terjangkau')
    summary = hasil.get('ringkasan_nutrisi_harian')
    assert summary is not None
    assert summary['status_energi'] == 'sebagian'
    assert summary['aktual_energi_kcal'] is None
    assert summary['status_protein'] == 'sebagian'
    assert summary['aktual_protein_g'] is None
    RencanaKeluarga(**hasil)


def test_integrasi_dua_snack_salah_satu_kosong(db, monkeypatch):
    asli = recommender._rakit_selingan
    panggilan = {'n': 0}

    def satu_kosong(*args, **kwargs):
        panggilan['n'] += 1
        if panggilan['n'] == 1:
            return asli(*args, **kwargs)
        return [], {
            'lewati': True, 'tidak_terjangkau': True,
            'alasan': 'tidak ada kandidat selingan yang terjangkau',
            'slot_ditinggalkan': [],
        }

    monkeypatch.setattr(recommender, '_rakit_selingan', satu_kosong)
    profil = ProfilKeluargaIn(**{
        **KELUARGA_5,
        'meals_per_day': 4,
        'meal_slots': ['sarapan', 'makan_siang', 'selingan_pagi',
                       'selingan_sore'],
    })
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    by_slot = {w['slot']: w for w in hasil['waktu_makan']}
    assert len(by_slot['selingan_pagi']['paket']) > 0
    assert by_slot['selingan_sore']['paket'] == []
    summary = hasil.get('ringkasan_nutrisi_harian')
    assert summary is not None
    assert summary['status_energi'] == 'sebagian'
    assert summary['aktual_energi_kcal'] is None
    RencanaKeluarga(**hasil)


def test_integrasi_dua_snack_kosong(db, monkeypatch):
    def kosong(*args, **kwargs):
        return [], {
            'lewati': True, 'tidak_terjangkau': True,
            'alasan': 'tidak ada kandidat selingan yang terjangkau',
            'slot_ditinggalkan': [],
        }

    monkeypatch.setattr(recommender, '_rakit_selingan', kosong)
    profil = ProfilKeluargaIn(**{
        **KELUARGA_5,
        'meals_per_day': 4,
        'meal_slots': ['sarapan', 'makan_siang', 'selingan_pagi',
                       'selingan_sore'],
    })
    hasil = recommender.rekomendasi_keluarga(db, profil, mode='komponen')
    assert hasil['status'] == 'ok'
    snacks = [w for w in hasil['waktu_makan']
              if w['slot'] in ('selingan_pagi', 'selingan_sore')]
    assert len(snacks) == 2
    assert all(w['paket'] == [] for w in snacks)
    summary = hasil.get('ringkasan_nutrisi_harian')
    assert summary is not None
    assert summary['status_energi'] == 'sebagian'
    assert summary['aktual_energi_kcal'] is None
    RencanaKeluarga(**hasil)
