"""Uji aturan status gizi dan identitas data produksi (Tahap 3)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services import nutrition_status as ns  # noqa: E402

NILAI = {'calories': 100.0, 'protein': 5.0, 'sodium_mg': None, 'sugar_g': None}


# ---------------------------------------------------------------- variasi gizi
def test_sumber_berbeda_bukan_duplikat():
    tkpi = ns.kunci_variant(1, 'raw', 'TKPI-2019', 'per_100g_edible')
    usda = ns.kunci_variant(1, 'raw', 'USDA-FDC', 'per_100g_edible')
    assert tkpi != usda, 'TKPI dan USDA harus dua catatan berbeda'


def test_identitas_sama_menghasilkan_kunci_sama():
    a = ns.kunci_variant(1, 'boiled', 'TKPI-2019', 'per_100g_edible')
    b = ns.kunci_variant(1, 'BOILED', ' tkpi-2019 ', 'per_100g_edible')
    assert a == b


def test_basis_berbeda_bukan_duplikat():
    a = ns.kunci_variant(1, 'raw', 'TKPI-2019', 'per_100g_edible')
    b = ns.kunci_variant(1, 'raw', 'TKPI-2019', 'per_100g_dry')
    assert a != b


# --------------------------------------------------------------- value_status
def test_verified_tanpa_sumber_ditolak():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_value_status(
            {'calories': {'status': 'verified'}}, NILAI, data_status='verified',
            source='TKPI')


def test_estimated_tanpa_metode_ditolak():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_value_status(
            {'protein': {'status': 'estimated'}}, NILAI,
            data_status='estimated', source='DatasetV2',
            estimation_method='proxy')


def test_unknown_tidak_boleh_punya_sumber():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_value_status(
            {'sodium_mg': {'status': 'unknown',
                           'source_ref': 'TKPI-2017-001'}}, NILAI,
            data_status='unverified', source='x')


def test_nilai_null_tidak_boleh_verified():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_value_status(
            {'sodium_mg': {'status': 'verified',
                           'source_ref': 'TKPI-2017-001'}}, NILAI,
            data_status='verified', source='TKPI')


def test_nilai_terisi_tidak_boleh_not_available():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_value_status(
            {'calories': {'status': 'not_available'}}, NILAI,
            data_status='unverified', source='x')


def test_nutrien_asing_ditolak():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_value_status(
            {'lemak_trans': {'status': 'unknown'}}, NILAI,
            data_status='unverified', source='x')


def test_status_asing_ditolak():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_value_status(
            {'calories': {'status': 'benar'}}, NILAI,
            data_status='unverified', source='x')


def test_status_record_tidak_dipakai_sebagai_validasi_nilai():
    # Status record bukan pengganti validasi per nilai; payload kosong tetap kosong.
    assert ns.validasi_value_status(
        {}, NILAI, data_status='verified', source=None) == {}


def test_value_status_sah_lolos():
    hasil = ns.validasi_value_status(
        {'sodium_mg': {'status': 'not_available'},
         'calories': {'status': 'verified', 'source_ref': 'TKPI-2017-001'}},
        NILAI, data_status='unverified', source='DatasetV2')
    assert hasil['sodium_mg']['status'] == 'not_available'
    assert hasil['calories']['source_ref'] == 'TKPI-2017-001'


# ------------------------------------------------------------ status efektif
def test_status_efektif_entri_menang():
    vs = {'calories': {'status': 'estimated',
                       'estimation_method': 'proxy'}}
    assert ns.status_efektif('calories', NILAI, vs, 'verified') == 'estimated'


def test_status_efektif_null_jadi_unknown():
    # NULL tanpa entri tidak mewarisi status record dan bukan not_available.
    assert ns.status_efektif('sodium_mg', NILAI, None, 'verified') == 'unknown'


def test_status_efektif_nilai_terisi_tidak_mewarisi_record():
    assert ns.status_efektif('protein', NILAI, None, 'verified') == 'unverified'


# ------------------------------------------------------------------- varian
def test_variant_key_asing_ditolak():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_variant(variant_key='digoreng', sumber='TKPI',
                            data_status='verified', estimation_method=None,
                            nilai={'calories': 1})


def test_varian_kosong_ditolak():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_variant(variant_key='raw', sumber='TKPI',
                            data_status='verified', estimation_method=None,
                            nilai={'calories': None})


def test_varian_tanpa_sumber_ditolak():
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_variant(variant_key='raw', sumber=None,
                            data_status='unverified', estimation_method=None,
                            nilai={'calories': 1})


def test_varian_sah():
    assert ns.validasi_variant(
        variant_key='boiled', sumber='TKPI', data_status='verified',
        estimation_method=None, nilai={'calories': 120}) == 'boiled'


# ---------------------------------------------------------------- produksi
def _prod(**kw):
    dasar = dict(commodity_name='Alpukat', region_id=None,
                 region_name='Kabupaten Madiun', period_year=2025,
                 period_month=None, data_kind='annual_production',
                 value=20548.0, unit='kuintal', mapping_status='unmapped',
                 ingredient_id=None)
    dasar.update(kw)
    return ns.validasi_produksi(**dasar)


def test_produksi_tanpa_bahan_sah():
    _prod()  # tidak melempar


def test_produksi_tanpa_wilayah_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _prod(region_name=None)


def test_tahunan_tidak_boleh_bulan():
    with pytest.raises(ns.DataTidakValid):
        _prod(period_month=3)


def test_bulanan_wajib_bulan():
    with pytest.raises(ns.DataTidakValid):
        _prod(data_kind='periodic_production', period_month=None)


def test_bulanan_bulan_tidak_sah():
    with pytest.raises(ns.DataTidakValid):
        _prod(data_kind='periodic_production', period_month=13)


def test_nilai_tanpa_satuan_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _prod(unit=None)


def test_bahan_kosong_tetapi_mapped_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _prod(mapping_status='mapped', ingredient_id=None)


def test_bahan_terisi_tetapi_unmapped_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _prod(mapping_status='unmapped', ingredient_id=7)


def test_nilai_negatif_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _prod(value=-1)


# ------------------------------------------------------------------ dedupe
def _d(**kw):
    dasar = dict(commodity_name='Alpukat', region_id=1, region_name='Kabupaten Madiun',
                 period_year=2025, period_month=None, data_kind='annual_production',
                 unit='kuintal', source_institution='BPS Kabupaten Madiun',
                 source_url='https://bps.go.id/a', source_document_id='DOC-1')
    dasar.update(kw)
    return ns.kunci_dedupe_produksi(**dasar)


def test_dedupe_sama_untuk_identitas_sama():
    assert _d() == _d()


@pytest.mark.parametrize('ubah', [
    dict(region_id=2), dict(period_year=2024), dict(unit='ton'),
    dict(source_institution='Dinas Pertanian'), dict(source_url='https://lain'),
    dict(source_document_id='DOC-2'), dict(data_kind='periodic_production',
                                           period_month=3),
])
def test_dedupe_membedakan_identitas(ubah):
    assert _d() != _d(**ubah)


def test_koreksi_nilai_tidak_mengubah_dedupe():
    assert _d() == _d()  # value tidak termasuk identitas


# ------------------------------------------------- identitas: normalisasi & NULL
def test_identitas_null_dan_kosong_sama():
    a = ns.kunci_variant(1, 'raw', None, None)
    b = ns.kunci_variant(1, 'raw', '', '   ')
    assert a == b


def test_identitas_tidak_ambigu_oleh_pemisah():
    # Bentuk gabungan "a|b"+"c" akan sama dengan "a"+"b|c"; JSON tidak.
    a = ns.kunci_variant(1, 'raw', 'a|b', 'c')
    b = ns.kunci_variant(1, 'raw', 'a', 'b|c')
    assert a != b


def test_identitas_beda_nilai_beda_kunci():
    nilai = [ns.kunci_variant(1, 'raw', 'TKPI', 'per_100g'),
             ns.kunci_variant(2, 'raw', 'TKPI', 'per_100g'),
             ns.kunci_variant(1, 'boiled', 'TKPI', 'per_100g'),
             ns.kunci_variant(1, 'raw', 'USDA', 'per_100g'),
             ns.kunci_variant(1, 'raw', 'TKPI', 'per_100g_dry')]
    assert len(set(nilai)) == len(nilai)


def test_dedupe_null_wilayah_tidak_ambigu():
    a = ns.kunci_dedupe_produksi(
        commodity_name='X', region_id=None, region_name=None, period_year=2025,
        period_month=None, data_kind='annual_production', unit='kg',
        source_institution='BPS', source_url=None, source_document_id=None)
    b = ns.kunci_dedupe_produksi(
        commodity_name='X', region_id=None, region_name='none', period_year=2025,
        period_month=None, data_kind='annual_production', unit='kg',
        source_institution='BPS', source_url=None, source_document_id=None)
    assert a != b


def test_dedupe_region_id_dan_nama_tidak_bertabrakan():
    a = ns.kunci_dedupe_produksi(
        commodity_name='X', region_id=1, region_name='apa saja', period_year=2025,
        period_month=None, data_kind='annual_production', unit='kg',
        source_institution='BPS', source_url=None, source_document_id=None)
    b = ns.kunci_dedupe_produksi(
        commodity_name='X', region_id=None, region_name='1', period_year=2025,
        period_month=None, data_kind='annual_production', unit='kg',
        source_institution='BPS', source_url=None, source_document_id=None)
    assert a != b


# ------------------------------------------------- status pada data produksi
def test_produksi_verified_wajib_sumber():
    with pytest.raises(ns.DataTidakValid):
        _prod(data_status='verified', source_institution=None, source_url=None)


def test_produksi_estimated_wajib_metode():
    with pytest.raises(ns.DataTidakValid):
        _prod(data_status='estimated', estimation_method=None)


def test_produksi_unknown_tidak_boleh_sumber():
    with pytest.raises(ns.DataTidakValid):
        _prod(data_status='unknown', source_institution='BPS')


def test_produksi_unverified_boleh_sumber():
    _prod(data_status='unverified', source_institution='BPS')


def test_produksi_status_asing_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _prod(data_status='pastibagus')


# -------------------------------------------------- pemilihan varian (desain)
def _v(i, status, prio=0, key='raw'):
    return {'id': i, 'variant_key': key, 'data_status': status,
            'source_priority': prio}


def test_pilih_varian_mengabaikan_unknown_dan_not_available():
    hasil = ns.pilih_varian([
        _v(1, 'unknown'), _v(2, 'not_available'), _v(3, 'estimated')])
    assert hasil['id'] == 3


def test_pilih_varian_semua_kosong_mengembalikan_none():
    assert ns.pilih_varian([_v(1, 'unknown'), _v(2, 'not_available')]) is None


def test_pilih_varian_prioritas_sumber():
    hasil = ns.pilih_varian([_v(1, 'verified', prio=0),
                             _v(2, 'unverified', prio=5)])
    assert hasil['id'] == 2, 'source_priority menang sebelum status'


def test_pilih_varian_status_lalu_id():
    assert ns.pilih_varian([_v(9, 'estimated'), _v(3, 'verified')])['id'] == 3
    assert ns.pilih_varian([_v(9, 'verified'), _v(3, 'verified')])['id'] == 3


def test_pilih_varian_menyaring_kondisi():
    hasil = ns.pilih_varian(
        [_v(1, 'verified', key='raw'), _v(2, 'unverified', key='boiled')],
        variant_key='boiled')
    assert hasil['id'] == 2


def test_reviewed_bukan_verified():
    hasil = ns.pilih_varian([_v(1, 'reviewed'), _v(2, 'verified')])
    assert hasil['id'] == 2, 'verified harus menang atas reviewed'
