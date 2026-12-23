"""Uji kontrak value_status per nutrien (Stage 5B.2A.2.2)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services import nutrition_status as ns  # noqa: E402

NILAI = {
    'calories': 0.0,
    'protein': 5.0,
    'bdd_percent': 100.0,
    'sodium_mg': None,
    'fat': None,
}


def _validasi(payload, nilai=None, **kwargs):
    return ns.validasi_value_status(
        payload, NILAI if nilai is None else nilai,
        data_status=kwargs.pop('data_status', None),
        source=kwargs.pop('source', None),
        **kwargs,
    )


# ---------------------------------------------------------------- A. nilai/status
def test_null_tanpa_status_menjadi_unknown():
    assert ns.status_efektif('sodium_mg', NILAI, None, 'reviewed') == 'unknown'


def test_nol_tanpa_status_menjadi_unverified():
    assert ns.status_efektif('calories', NILAI, None, 'reviewed') == 'unverified'


def test_nilai_positif_tanpa_status_menjadi_unverified():
    assert ns.status_efektif('protein', NILAI, None, 'reviewed') == 'unverified'


def test_null_dengan_unknown_valid():
    hasil = _validasi({'sodium_mg': {'status': 'unknown'}})
    assert hasil['sodium_mg']['status'] == 'unknown'


def test_null_dengan_not_available_valid():
    hasil = _validasi({'sodium_mg': {'status': 'not_available'}})
    assert hasil['sodium_mg']['status'] == 'not_available'


def test_null_dengan_verified_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'sodium_mg': {
            'status': 'verified', 'source_ref': 'TKPI-2017-001'}})


def test_null_dengan_reviewed_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'sodium_mg': {
            'status': 'reviewed', 'reviewer': 'nutrition_reviewer',
            'reviewed_at': '2026-12-18'}})


def test_null_dengan_estimated_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'sodium_mg': {
            'status': 'estimated', 'estimation_method': 'proxy'}})


def test_angka_dengan_unknown_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {'status': 'unknown'}})


def test_angka_dengan_not_available_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {'status': 'not_available'}})


# ---------------------------------------------------------- B. independensi status
def test_setiap_nutrien_punya_status_sendiri():
    hasil = _validasi({
        'calories': {'status': 'verified', 'source_ref': 'TKPI-2017-001'},
        'protein': {'status': 'unverified'},
        'sodium_mg': {'status': 'unknown'},
        'fat': {'status': 'not_available'},
    })
    assert hasil['calories']['status'] == 'verified'
    assert hasil['protein']['status'] == 'unverified'
    assert hasil['sodium_mg']['status'] == 'unknown'
    assert hasil['fat']['status'] == 'not_available'


def test_status_record_tidak_diwariskan_ke_nutrien():
    assert ns.status_efektif('calories', NILAI, None, 'reviewed') == 'unverified'
    assert ns.status_efektif('sodium_mg', NILAI, None, 'reviewed') == 'unknown'


def test_status_satu_nutrien_tidak_mempengaruhi_nutrien_lain():
    hasil = _validasi({
        'calories': {'status': 'verified', 'source_ref': 'TKPI-2017-001'},
    })
    assert set(hasil) == {'calories'}
    assert ns.status_efektif('protein', NILAI, hasil, None) == 'unverified'
    assert ns.status_efektif('sodium_mg', NILAI, hasil, None) == 'unknown'


def test_null_satu_nutrien_tidak_mengubah_status_nutrien_lain():
    hasil = _validasi({
        'protein': {'status': 'unverified'},
        'sodium_mg': {'status': 'unknown'},
    })
    assert ns.status_efektif('protein', NILAI, hasil, None) == 'unverified'
    assert ns.status_efektif('sodium_mg', NILAI, hasil, None) == 'unknown'


def test_nilai_nol_tidak_disamakan_dengan_null():
    assert ns.status_efektif('calories', {'calories': 0.0}, None, None) == 'unverified'
    assert ns.status_efektif('sodium_mg', {'sodium_mg': None}, None, None) == 'unknown'
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {'status': 'unknown'}})


# ------------------------------------------------------------------- C. verified
def test_verified_tanpa_referensi_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {'status': 'verified'}})


def test_verified_dengan_source_ref_valid():
    hasil = _validasi({'calories': {
        'status': 'verified', 'source_ref': 'TKPI-2017-001'}})
    assert hasil['calories']['status'] == 'verified'
    assert hasil['calories']['source_ref'] == 'TKPI-2017-001'


def test_verified_dengan_source_url_valid():
    hasil = _validasi({'calories': {
        'status': 'verified', 'source_url': 'https://example.org/tkpi/1'}})
    assert hasil['calories']['status'] == 'verified'


def test_verified_dengan_referensi_kosong_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {
            'status': 'verified', 'source_ref': '', 'source_url': ''}})


def test_verified_nama_sumber_umum_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {'status': 'verified', 'source_ref': 'TKPI'}})


# ------------------------------------------------------------------- D. reviewed
def test_reviewed_tanpa_reviewer_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'protein': {
            'status': 'reviewed', 'reviewed_at': '2026-12-18'}})


def test_reviewed_tanpa_reviewed_at_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'protein': {
            'status': 'reviewed', 'reviewer': 'nutrition_reviewer'}})


def test_reviewed_dengan_waktu_tidak_valid_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'protein': {
            'status': 'reviewed', 'reviewer': 'nutrition_reviewer',
            'reviewed_at': '18-12-2026'}})


def test_reviewed_dengan_metadata_lengkap_diterima():
    hasil = _validasi({'protein': {
        'status': 'reviewed',
        'reviewer': 'nutrition_reviewer',
        'reviewed_at': '2026-12-18',
        'note': 'Sudah ditinjau',
    }})
    assert hasil['protein']['status'] == 'reviewed'
    assert hasil['protein']['reviewer'] == 'nutrition_reviewer'


def test_reviewed_tidak_otomatis_menjadi_verified():
    assert ns.status_efektif(
        'protein', NILAI, {'protein': {'status': 'reviewed'}}, 'verified') == 'reviewed'


# --------------------------------------------------------- E. estimated/unverified
def test_estimated_tanpa_metode_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'protein': {'status': 'estimated'}})


def test_estimated_dengan_metode_diterima():
    hasil = _validasi({'protein': {
        'status': 'estimated', 'estimation_method': 'konversi protein kasar'}})
    assert hasil['protein']['status'] == 'estimated'
    assert hasil['protein']['estimation_method'] == 'konversi protein kasar'


def test_unverified_dengan_nilai_numerik_diterima():
    hasil = _validasi({'protein': {'status': 'unverified'}})
    assert hasil['protein']['status'] == 'unverified'


def test_unverified_tidak_promosi_dengan_source_ref():
    hasil = _validasi({'protein': {
        'status': 'unverified', 'source_ref': 'TKPI-2017-001'}})
    assert hasil['protein']['status'] == 'unverified'
    assert ns.status_efektif('protein', NILAI, hasil, 'verified') == 'unverified'


# ------------------------------------------------------ F. nutrien/kompatibilitas
def test_bdd_percent_mempunyai_status_independen():
    hasil = _validasi({'bdd_percent': {'status': 'unverified'}})
    assert hasil['bdd_percent']['status'] == 'unverified'
    assert ns.status_efektif('bdd_percent', NILAI, hasil, 'verified') == 'unverified'


def test_bdd_percent_null_tidak_boleh_verified():
    with pytest.raises(ns.DataTidakValid):
        _validasi(
            {'bdd_percent': {'status': 'verified', 'source_ref': 'TKPI-2017-001'}},
            {'bdd_percent': None},
        )


def test_nutrien_asing_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'lemak_trans': {'status': 'unknown'}})


def test_json_kosong_dan_null_konsisten():
    assert _validasi(None) == {}
    assert _validasi('') == {}
    assert _validasi('null') == {}
    assert _validasi({}) == {}


def test_pemanggil_tanpa_parameter_record_tetap_didukung():
    hasil = ns.validasi_value_status(
        {'protein': {'status': 'unverified'}}, NILAI)
    assert hasil['protein']['status'] == 'unverified'


def test_verified_dengan_source_url_tidak_valid_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {
            'status': 'verified', 'source_url': 'bukan-url'}})


def test_json_rusak_menghasilkan_error_jelas():
    with pytest.raises(ns.DataTidakValid, match='JSON tidak valid'):
        _validasi('{rusak')


def test_bentuk_json_tidak_sesuai_kontrak_ditolak():
    with pytest.raises(ns.DataTidakValid):
        _validasi([])
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': 'verified'})
    with pytest.raises(ns.DataTidakValid):
        _validasi({'calories': {'status': 'verified', 'sumber': 'TKPI-2017-001'}})


def test_variant_dan_pilih_varian_tidak_regresi():
    assert ns.validasi_variant(
        variant_key='boiled', sumber='TKPI', data_status='verified',
        estimation_method=None, nilai={'calories': 120}) == 'boiled'
    assert ns.pilih_varian([
        {'id': 1, 'variant_key': 'raw', 'data_status': 'unknown',
         'source_priority': 0},
        {'id': 2, 'variant_key': 'raw', 'data_status': 'estimated',
         'source_priority': 0},
    ])['id'] == 2


def test_validasi_produksi_tidak_regresi():
    ns.validasi_produksi(
        commodity_name='Alpukat', region_id=None, region_name='Kabupaten Madiun',
        period_year=2025, period_month=None, data_kind='annual_production',
        value=20548.0, unit='kuintal', mapping_status='unmapped',
        ingredient_id=None, data_status='unverified', source_institution='BPS')
    with pytest.raises(ns.DataTidakValid):
        ns.validasi_produksi(
            commodity_name='Alpukat', region_id=None, region_name='Kabupaten Madiun',
            period_year=2025, period_month=None, data_kind='annual_production',
            value=20548.0, unit='kuintal', mapping_status='unmapped',
            ingredient_id=None, data_status='verified',
            source_institution=None, source_url=None)
