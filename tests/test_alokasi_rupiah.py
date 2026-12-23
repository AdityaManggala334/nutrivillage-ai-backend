"""Tahap 2b — pembagian rupiah largest remainder (F5)."""
from __future__ import annotations

import copy
import itertools
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services import nutrition_core as core  # noqa: E402

ANGGARAN_UJI = [1_000, 10_000, 50_000, 100_000, 1_000_003]


def _kombinasi_valid_16():
    selingan_urut = sorted(core.SELINGAN_SLOTS)
    hasil = []
    for nu in (2, 3):
        for ns in (0, 1, 2):
            for u in itertools.combinations(core.SLOT_UTAMA, nu):
                for s in itertools.combinations(selingan_urut, ns):
                    sl = [x for x in core.URUT_SESI if x in u or x in s]
                    if len(sl) <= core.MAKS_WAKTU_MAKAN:
                        hasil.append(sl)
    return hasil


KOMBINASI_16 = _kombinasi_valid_16()


@pytest.mark.parametrize('anggaran', ANGGARAN_UJI)
@pytest.mark.parametrize('sl', KOMBINASI_16, ids=lambda x: '+'.join(x))
def test_pembagian_rupiah_tepat(anggaran, sl):
    energi_sebelum = core.alokasi_sesi(sl, core.BOBOT_ENERGI_SESI)
    shares = core.alokasi_sesi(sl, core.BOBOT_ANGGARAN_SESI)
    salinan = copy.deepcopy(shares)

    rp = core.alokasi_anggaran_rupiah(anggaran, shares)

    assert sum(rp.values()) == anggaran
    assert set(rp) == set(sl)
    assert all(isinstance(v, int) and not isinstance(v, bool) for v in rp.values())
    assert all(v >= 0 for v in rp.values())
    assert shares == salinan, 'shares tidak boleh dimutasi'
    assert core.alokasi_sesi(sl, core.BOBOT_ENERGI_SESI) == energi_sebelum


# ------------------------------------------------------- determinisme & tie
def test_tie_break_urutan_kanonik():
    # 0,5/0,5 pada Rp1 -> pecahan sama; sarapan lebih awal di URUT_SESI menang.
    shares = {'makan_malam': 0.5, 'sarapan': 0.5}
    assert core.alokasi_anggaran_rupiah(1, shares) == {
        'sarapan': 1, 'makan_malam': 0}


def test_tie_break_selingan_urutan_kanonik():
    shares = {'selingan_sore': 0.5, 'selingan_pagi': 0.5}
    hasil = core.alokasi_anggaran_rupiah(1, shares)
    assert hasil == {'selingan_pagi': 1, 'selingan_sore': 0}
    assert list(hasil) == ['selingan_pagi', 'selingan_sore']


def test_urutan_dictionary_tidak_mengubah_hasil():
    shares_asli = {
        'sarapan': 0.20, 'selingan_pagi': 0.10, 'makan_siang': 0.35,
        'selingan_sore': 0.10, 'makan_malam': 0.25,
    }
    acuan = core.alokasi_anggaran_rupiah(1_000_003, shares_asli)
    for urutan in itertools.permutations(shares_asli):
        shares = {k: shares_asli[k] for k in urutan}
        assert core.alokasi_anggaran_rupiah(1_000_003, shares) == acuan


def test_shares_tidak_dimutasi():
    shares = {'sarapan': 0.20, 'makan_siang': 0.35, 'makan_malam': 0.25,
              'selingan_pagi': 0.10, 'selingan_sore': 0.10}
    salinan = copy.deepcopy(shares)
    core.alokasi_anggaran_rupiah(50_000, shares)
    assert shares == salinan


# ------------------------------------------------------------- zero share
def test_zero_share_diperbolehkan():
    hasil = core.alokasi_anggaran_rupiah(
        1_000, {'sarapan': 0.4, 'makan_siang': 0.6, 'makan_malam': 0.0})
    assert hasil == {'sarapan': 400, 'makan_siang': 600, 'makan_malam': 0}


def test_total_nol_semua_nol():
    hasil = core.alokasi_anggaran_rupiah(
        0, {'sarapan': 0.5, 'makan_malam': 0.5})
    assert hasil == {'sarapan': 0, 'makan_malam': 0}
    assert sum(hasil.values()) == 0


# ------------------------------------------------------- validasi anggaran
def test_total_float_integral_diterima():
    assert core.alokasi_anggaran_rupiah(
        50_000.0, {'sarapan': 0.5, 'makan_malam': 0.5}) == {
            'sarapan': 25_000, 'makan_malam': 25_000}


@pytest.mark.parametrize('nilai,pesan', [
    (-1, 'negatif'),
    (-0.0, None),           # -0.0 setara 0, bukan negatif
    (1_000.5, 'bulat'),
    (True, 'bilangan rupiah'),
    (False, 'bilangan rupiah'),
    ('1000', 'bilangan rupiah'),
    (None, 'bilangan rupiah'),
    (float('nan'), 'hingga'),
    (float('inf'), 'hingga'),
    (float('-inf'), 'hingga'),
])
def test_total_tidak_valid(nilai, pesan):
    shares = {'sarapan': 0.5, 'makan_malam': 0.5}
    if pesan is None:
        assert core.alokasi_anggaran_rupiah(nilai, shares) == {
            'sarapan': 0, 'makan_malam': 0}
        return
    with pytest.raises(ValueError, match=pesan):
        core.alokasi_anggaran_rupiah(nilai, shares)


# -------------------------------------------------------- validasi shares
@pytest.mark.parametrize('shares,pesan', [
    ({}, 'kosong'),
    ('bukan mapping', 'mapping'),
    ([0.5, 0.5], 'mapping'),
    ({'brunch': 1.0}, 'tidak dikenal'),
    ({'sarapan': -0.1, 'makan_malam': 1.1}, 'negatif'),
    ({'sarapan': float('nan'), 'makan_malam': 1.0}, 'hingga'),
    ({'sarapan': float('inf'), 'makan_malam': 0.5}, 'hingga'),
    ({'sarapan': True, 'makan_malam': 0.0}, 'bukan angka valid'),
    ({'sarapan': '0.5', 'makan_malam': '0.5'}, 'bukan angka valid'),
    ({'sarapan': 0.5, 'makan_malam': 0.4}, 'harus 1,0'),
    ({'sarapan': 0.6, 'makan_malam': 0.5}, 'harus 1,0'),
])
def test_shares_tidak_valid(shares, pesan):
    with pytest.raises(ValueError, match=pesan):
        core.alokasi_anggaran_rupiah(10_000, shares)


def test_toleransi_shares_1e_min_6_dan_total_tetap_tepat():
    shares = {'sarapan': 0.5, 'makan_malam': 0.4999995}  # selisih 5e-7
    hasil = core.alokasi_anggaran_rupiah(1_000_003, shares)
    assert sum(hasil.values()) == 1_000_003
    assert all(v >= 0 for v in hasil.values())


def test_stabilitas_desimal_bukan_float():
    # 0.1 + 0.2 != 0.3 di float; fungsi memakai Decimal(str(...)) sehingga
    # kuota 0,1 / 0,2 / 0,7 dari Rp1 tetap menghasilkan pecahan yang benar.
    shares = {'sarapan': 0.1, 'makan_siang': 0.2, 'makan_malam': 0.7}
    assert 0.1 + 0.2 != 0.3
    assert core.alokasi_anggaran_rupiah(1, shares) == {
        'sarapan': 0, 'makan_siang': 0, 'makan_malam': 1}
    hasil = core.alokasi_anggaran_rupiah(1_000_003, shares)
    assert sum(hasil.values()) == 1_000_003
    assert all(isinstance(v, int) for v in hasil.values())
