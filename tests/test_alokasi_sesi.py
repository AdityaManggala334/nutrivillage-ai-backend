"""Gerbang Tahap 2 — distribusi sesi, hitungan sesi, dan validasi slot."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.schemas.recommendation import ProfilKeluargaIn  # noqa: E402
from app.services import nutrition_core as core  # noqa: E402

ANGGOTA = [dict(name='Budi', age=30, gender='laki-laki', weight_kg=65,
                height_cm=170, activity_level='sedang', allergies=[])]

#: Sembilan kombinasi yang disepakati (utama, selingan).
KOMBINASI = [
    (['sarapan', 'makan_siang', 'makan_malam'], []),
    (['sarapan', 'makan_siang', 'makan_malam'], ['selingan_pagi']),
    (['sarapan', 'makan_siang', 'makan_malam'], ['selingan_sore']),
    (['sarapan', 'makan_siang', 'makan_malam'], ['selingan_pagi', 'selingan_sore']),
    (['sarapan', 'makan_malam'], []),
    (['sarapan', 'makan_malam'], ['selingan_pagi']),
    (['sarapan', 'makan_malam'], ['selingan_sore']),
    (['sarapan', 'makan_malam'], ['selingan_pagi', 'selingan_sore']),
    (['sarapan', 'makan_siang'], ['selingan_pagi']),
]


def slots(utama, selingan):
    return [s for s in core.URUT_SESI if s in utama or s in selingan]


# ------------------------------------------------------------- konfigurasi
def test_bobot_dasar_identik_dan_berjumlah_satu():
    harap = {'sarapan': 0.20, 'selingan_pagi': 0.10, 'makan_siang': 0.35,
             'selingan_sore': 0.10, 'makan_malam': 0.25}
    assert core.BOBOT_ENERGI_SESI == harap
    assert core.BOBOT_ANGGARAN_SESI == harap
    assert abs(sum(core.BOBOT_ENERGI_SESI.values()) - 1.0) < 1e-9
    assert core.CAP_SELINGAN_SESI == 0.15


def test_energi_dan_anggaran_objek_berbeda():
    # Dua konfigurasi independen: bukan alias objek yang sama.
    assert core.BOBOT_ENERGI_SESI is not core.BOBOT_ANGGARAN_SESI


# ---------------------------------------------------------------- hitungan
@pytest.mark.parametrize('utama,selingan', KOMBINASI)
def test_hitung_sesi(utama, selingan):
    info = core.hitung_sesi(slots(utama, selingan))
    assert info['main_meals_count'] == len(utama)
    assert info['snack_sessions_count'] == len(selingan)
    assert info['total_meal_sessions'] == len(utama) + len(selingan)


def test_hitung_sesi_mengabaikan_urutan_masukan():
    a = core.hitung_sesi(['makan_malam', 'selingan_sore', 'sarapan'])
    b = core.hitung_sesi(['sarapan', 'selingan_sore', 'makan_malam'])
    assert a == b
    assert a['slots'] == ('sarapan', 'selingan_sore', 'makan_malam')


def test_hitung_sesi_menolak_slot_asing():
    with pytest.raises(ValueError):
        core.hitung_sesi(['sarapan', 'brunch'])


# -------------------------------------------------------------- distribusi
@pytest.mark.parametrize('utama,selingan', KOMBINASI)
@pytest.mark.parametrize('basis', [core.BOBOT_ENERGI_SESI, core.BOBOT_ANGGARAN_SESI],
                         ids=['energi', 'anggaran'])
def test_alokasi_sembilan_kombinasi(utama, selingan, basis):
    s = slots(utama, selingan)
    hasil = core.alokasi_sesi(s, basis)
    assert abs(sum(hasil.values()) - 1.0) < 1e-9
    assert set(hasil) == set(s)
    assert all(v >= 0 for v in hasil.values())
    for slot, nilai in hasil.items():
        if slot in core.SELINGAN_SLOTS:
            assert nilai <= core.CAP_SELINGAN_SESI + 1e-12, (slot, nilai)
        else:
            assert nilai > 0


def test_alokasi_pola_lengkap_sama_dengan_bobot_dasar():
    s = list(core.URUT_SESI)
    assert core.alokasi_sesi(s) == pytest.approx(core.BOBOT_ENERGI_SESI)


def test_alokasi_3utama_1selingan():
    hasil = core.alokasi_sesi(['sarapan', 'selingan_pagi', 'makan_siang',
                               'makan_malam'])
    assert hasil['selingan_pagi'] == pytest.approx(0.10 / 0.90)
    assert hasil['makan_siang'] > hasil['makan_malam'] > hasil['sarapan']


def test_alokasi_cap_selingan_15_persen():
    """2 utama + 1 selingan: normalisasi mentah > 15%, jadi dibatasi."""
    s = ['sarapan', 'selingan_pagi', 'makan_siang']
    mentah = 0.10 / (0.20 + 0.10 + 0.35)
    assert mentah > 0.15
    hasil = core.alokasi_sesi(s)
    assert hasil['selingan_pagi'] == pytest.approx(0.15)
    assert hasil['sarapan'] + hasil['makan_siang'] == pytest.approx(0.85)
    assert hasil['makan_siang'] > hasil['sarapan']


def test_alokasi_slot_tidak_dipilih_tidak_mendapat_bagian():
    hasil = core.alokasi_sesi(['sarapan', 'makan_malam'])
    assert 'makan_siang' not in hasil
    assert 'selingan_pagi' not in hasil


def test_alokasi_tanpa_makan_utama_ditolak():
    with pytest.raises(ValueError):
        core.alokasi_sesi(['selingan_pagi'])


def test_alokasi_basis_tidak_dimutasi():
    basis = dict(core.BOBOT_ENERGI_SESI)
    salinan = copy.deepcopy(basis)
    core.alokasi_sesi(['sarapan', 'makan_malam'], basis)
    assert basis == salinan


# ------------------------------------------------------------ independensi
def test_distribusi_energi_dan_anggaran_independen(monkeypatch):
    s = ['sarapan', 'selingan_pagi', 'makan_siang', 'selingan_sore', 'makan_malam']
    sebelum = core.alokasi_sesi(s, core.BOBOT_ANGGARAN_SESI)
    # Ubah HANYA bobot energi.
    monkeypatch.setitem(core.BOBOT_ENERGI_SESI, 'makan_siang', 0.90)
    sesudah = core.alokasi_sesi(s, core.BOBOT_ANGGARAN_SESI)
    assert sebelum == pytest.approx(sesudah)


def test_distribusi_anggaran_tidak_bergantung_energi():
    s = ['sarapan', 'makan_siang']
    anggaran = dict(core.BOBOT_ANGGARAN_SESI)
    anggaran['makan_siang'] = 0.60      # sengaja berbeda dari energi
    hasil_a = core.alokasi_sesi(s, anggaran)
    hasil_e = core.alokasi_sesi(s, core.BOBOT_ENERGI_SESI)
    assert hasil_a['makan_siang'] == pytest.approx(0.75)
    assert hasil_e['makan_siang'] == pytest.approx(0.35 / 0.55)
    assert hasil_a != hasil_e


# --------------------------------------------------------------- rounding
def test_pembulatan_alokasi_rupiah_tidak_melebihi_anggaran():
    total = 50_000
    for utama, selingan in KOMBINASI:
        s = slots(utama, selingan)
        hasil = core.alokasi_sesi(s, core.BOBOT_ANGGARAN_SESI)
        rupiah = {slot: round(total * v) for slot, v in hasil.items()}
        assert sum(rupiah.values()) == total, (utama, selingan, rupiah)
        assert all(v >= 0 for v in rupiah.values())


# -------------------------------------------------------- validasi skema
def _profil(**kw):
    dasar = dict(daily_budget=50_000, region='Kabupaten Madiun',
                 include_susu=True, members=ANGGOTA)
    dasar.update(kw)
    return ProfilKeluargaIn(**dasar)


def test_slot_duplikat_ditolak():
    with pytest.raises(ValidationError):
        _profil(meal_slots=['sarapan', 'sarapan', 'makan_malam'])


def test_slot_tidak_dikenal_ditolak():
    with pytest.raises(ValidationError):
        _profil(meal_slots=['sarapan', 'brunch', 'makan_malam'])


def test_satu_makan_utama_ditolak():
    with pytest.raises(ValidationError, match='Minimal 2 makan utama'):
        _profil(meal_slots=['makan_malam'])


def test_dua_makan_utama_tanpa_selingan_diterima():
    p = _profil(meal_slots=['sarapan', 'makan_malam'], meals_per_day=2)
    assert p.counts['main_meals_count'] == 2
    assert p.counts['snack_sessions_count'] == 0


def test_total_sesi_lebih_dari_lima_ditolak():
    with pytest.raises(ValidationError):
        _profil(meal_slots=['sarapan', 'selingan_pagi', 'makan_siang',
                            'selingan_sore', 'makan_malam', 'makan_malam'])


def test_meals_per_day_tidak_konsisten_ditolak():
    with pytest.raises(ValidationError, match='harus sama dengan jumlah'):
        _profil(meal_slots=['sarapan', 'makan_siang', 'makan_malam'],
                meals_per_day=5)


def test_meals_per_day_konsisten_diterima():
    p = _profil(meal_slots=['sarapan', 'makan_siang', 'makan_malam'],
                meals_per_day=3)
    assert p.counts['total_meal_sessions'] == 3


def test_meals_per_day_tidak_dikirim_tidak_dicek():
    # Model default meals_per_day=3, tapi tidak dikirim -> tidak dibandingkan.
    p = _profil(meal_slots=['sarapan', 'makan_malam'])
    assert p.counts['total_meal_sessions'] == 2


def test_meal_slots_kosong_memakai_bawaan():
    p = _profil(meals_per_day=5)
    assert p.counts['main_meals_count'] == 3
    assert p.counts['snack_sessions_count'] == 2


def test_meals_per_day_kosong_dengan_tiga_utama_diterima():
    # Tanpa meal_slots, bawaan 3 slot utama dipakai dan lolos validasi.
    p = _profil(meals_per_day=3)
    assert p.counts['slots'] == ('sarapan', 'makan_siang', 'makan_malam')


# -------------------------------------- hardening Tahap 2b (F1, F2, F3, F4)
def _kombinasi_valid_16():
    import itertools

    selingan_urut = sorted(core.SELINGAN_SLOTS)
    hasil = []
    for nu in (2, 3):
        for ns in (0, 1, 2):
            for u in itertools.combinations(core.SLOT_UTAMA, nu):
                for s in itertools.combinations(selingan_urut, ns):
                    sl = slots(u, s)
                    if len(sl) <= core.MAKS_WAKTU_MAKAN:
                        hasil.append(sl)
    return hasil


KOMBINASI_16 = _kombinasi_valid_16()


def test_kombinasi_valid_berjumlah_16():
    assert len(KOMBINASI_16) == 16
    assert len({tuple(x) for x in KOMBINASI_16}) == 16


@pytest.mark.parametrize('sl', KOMBINASI_16, ids=lambda x: '+'.join(x))
@pytest.mark.parametrize('basis', [core.BOBOT_ENERGI_SESI, core.BOBOT_ANGGARAN_SESI],
                         ids=['energi', 'anggaran'])
def test_seluruh_16_kombinasi_100_persen(sl, basis):
    hasil = core.alokasi_sesi(sl, basis)
    assert set(hasil) == set(sl)
    assert abs(sum(hasil.values()) - 1.0) < 1e-9
    assert all(v >= 0 for v in hasil.values())
    for slot, nilai in hasil.items():
        if slot in core.SELINGAN_SLOTS:
            assert nilai <= core.CAP_SELINGAN_SESI + 1e-12
        else:
            assert nilai > 0


# --- F3: duplikat & minimal dua makan utama di fungsi internal ---
def test_hitung_sesi_menolak_duplikat():
    with pytest.raises(ValueError, match='duplikat'):
        core.hitung_sesi(['sarapan', 'sarapan', 'makan_malam'])


def test_alokasi_sesi_menolak_duplikat():
    with pytest.raises(ValueError, match='duplikat'):
        core.alokasi_sesi(['sarapan', 'sarapan', 'makan_malam'])


def test_hitung_sesi_menolak_satu_makan_utama():
    with pytest.raises(ValueError, match='Minimal 2 makan utama'):
        core.hitung_sesi(['makan_malam'])


def test_hitung_sesi_menolak_kosong():
    with pytest.raises(ValueError, match='Minimal 2 makan utama'):
        core.hitung_sesi([])


def test_alokasi_sesi_menolak_satu_makan_utama():
    with pytest.raises(ValueError, match='Minimal 2 makan utama'):
        core.alokasi_sesi(['makan_malam'])


def test_alokasi_sesi_menolak_slot_asing():
    with pytest.raises(ValueError, match='tidak dikenal'):
        core.alokasi_sesi(['sarapan', 'brunch', 'makan_malam'])


# --- F1/F2: validasi cap ---
CAP_TERPILIH_SELINGAN = ['sarapan', 'selingan_pagi', 'makan_malam']


@pytest.mark.parametrize('cap,pesan', [
    (-0.1, 'negatif'),
    (-1e-9, 'negatif'),
    (1.01, 'lebih dari 1'),
    (1.5, 'lebih dari 1'),
    (float('nan'), 'hingga'),
    (float('inf'), 'hingga'),
    (float('-inf'), 'hingga'),
    ('0.15', 'angka'),
    (True, 'angka'),
    (None, 'angka'),
])
def test_cap_tidak_valid_ditolak(cap, pesan):
    with pytest.raises(ValueError, match=pesan):
        core.alokasi_sesi(CAP_TERPILIH_SELINGAN, cap=cap)


def test_cap_nol_dengan_selingan_ditolak():
    with pytest.raises(ValueError, match='cap=0'):
        core.alokasi_sesi(CAP_TERPILIH_SELINGAN, cap=0)


def test_cap_nol_tanpa_selingan_diterima():
    hasil = core.alokasi_sesi(['sarapan', 'makan_malam'], cap=0)
    assert abs(sum(hasil.values()) - 1.0) < 1e-9
    assert hasil['sarapan'] == pytest.approx(0.20 / 0.45)
    assert hasil['makan_malam'] == pytest.approx(0.25 / 0.45)


def test_cap_satu_diterima():
    sl = list(core.URUT_SESI)
    hasil = core.alokasi_sesi(sl, cap=1)
    assert hasil == pytest.approx(core.BOBOT_ENERGI_SESI)
    assert abs(sum(hasil.values()) - 1.0) < 1e-9


def test_cap_default_batas_15_persen_tetap():
    hasil = core.alokasi_sesi(['sarapan', 'selingan_pagi', 'makan_siang'])
    assert hasil['selingan_pagi'] == pytest.approx(0.15)
    assert abs(sum(hasil.values()) - 1.0) < 1e-9


# --- F4/F6: validasi bobot slot terpilih ---
@pytest.mark.parametrize('basis,pesan', [
    ({}, 'tidak tersedia'),
    ({'sarapan': 0.5}, 'tidak tersedia'),
    ('bukan mapping', 'mapping'),
    ({'sarapan': 0.5, 'makan_malam': 0.0}, 'nol'),
    ({'sarapan': 0.5, 'makan_malam': -0.1}, 'negatif'),
    ({'sarapan': 0.5, 'makan_malam': float('nan')}, 'hingga'),
    ({'sarapan': 0.5, 'makan_malam': float('inf')}, 'hingga'),
    ({'sarapan': 0.5, 'makan_malam': True}, 'bukan angka valid'),
    ({'sarapan': 0.5, 'makan_malam': '0.5'}, 'bukan angka valid'),
])
def test_bobot_tidak_valid_ditolak(basis, pesan):
    with pytest.raises(ValueError, match=pesan):
        core.alokasi_sesi(['sarapan', 'makan_malam'], basis)


def test_bobot_slot_tidak_terpilih_diabaikan():
    basis = {'sarapan': 0.4, 'makan_malam': 0.6,
             'makan_siang': 0.0, 'selingan_pagi': 'bukan angka'}
    hasil = core.alokasi_sesi(['sarapan', 'makan_malam'], basis)
    assert hasil == pytest.approx({'sarapan': 0.4, 'makan_malam': 0.6})
