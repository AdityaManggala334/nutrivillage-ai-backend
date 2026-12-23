"""Stage 4C.6.2 — agregasi numerik nutrisi harian keluarga."""
from __future__ import annotations

import math

import pytest

from app.schemas.recommendation import RingkasanNutrisiHarian
from app.services import recommender


def _menu(**nilai) -> dict:
    data = {
        'kalori': 100.0, 'protein': 10.0, 'karbohidrat': 20.0,
        'lemak': 5.0, 'serat': 2.0, 'gizi_tidak_tersedia': (),
    }
    data.update(nilai)
    return data


def _sesi(*recipe_ids: str, paket: bool = True) -> dict:
    return {
        'slot': 'sarapan',
        'paket': [{'recipe_id': rid} for rid in recipe_ids] if paket else [],
    }


def _snapshot(**menu) -> dict:
    return {'menu': menu}


def _summary(menus, sessions, *, faktor=3.21, target_e=1000.0, target_p=50.0):
    return recommender._agregasi_nutrisi_harian(
        sessions, _snapshot(**menus), faktor, target_e, target_p)


def test_semua_nutrisi_lengkap_dan_faktor_sekali():
    menus = {'1': _menu(), '2': _menu(kalori=200, protein=20, karbohidrat=40,
                                      lemak=10, serat=4)}
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil['status_energi'] == 'lengkap'
    assert hasil['status_protein'] == 'lengkap'
    assert hasil['status_karbohidrat'] == 'lengkap'
    assert hasil['status_lemak'] == 'lengkap'
    assert hasil['status_serat'] == 'lengkap'
    assert hasil['aktual_energi_kcal'] == pytest.approx(963.0)
    assert hasil['aktual_protein_g'] == pytest.approx(96.3)
    assert hasil['aktual_karbohidrat_g'] == pytest.approx(192.6)
    assert hasil['aktual_lemak_g'] == pytest.approx(48.15)
    assert hasil['aktual_serat_g'] == pytest.approx(19.26)
    assert hasil['target_energi_harian_kcal'] == 1000.0
    assert hasil['target_protein_harian_g'] == 50.0
    assert hasil['persen_energi'] == pytest.approx(96.3)
    assert hasil['persen_protein'] == pytest.approx(192.6)
    RingkasanNutrisiHarian(**hasil)


def test_nilai_energi_null_tidak_menjadi_nol():
    menus = {'1': _menu(kalori=None, gizi_tidak_tersedia=('kalori',)),
             '2': _menu()}
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil['aktual_energi_kcal'] is None
    assert hasil['status_energi'] == 'sebagian'
    assert hasil['persen_energi'] is None
    assert hasil['status_protein'] == 'lengkap'
    assert hasil['aktual_protein_g'] == pytest.approx(64.2)
    RingkasanNutrisiHarian(**hasil)


def test_nilai_protein_null_secara_independen():
    menus = {'1': _menu(protein=None, gizi_tidak_tersedia=('protein',)),
             '2': _menu()}
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil['aktual_protein_g'] is None
    assert hasil['status_protein'] == 'sebagian'
    assert hasil['persen_protein'] is None
    assert hasil['status_energi'] == 'lengkap'
    RingkasanNutrisiHarian(**hasil)


@pytest.mark.parametrize('kunci, field_aktual, field_status', [
    ('karbohidrat', 'aktual_karbohidrat_g', 'status_karbohidrat'),
    ('lemak', 'aktual_lemak_g', 'status_lemak'),
    ('serat', 'aktual_serat_g', 'status_serat'),
])
def test_nilai_karbohidrat_lemak_serat_null_independen(kunci, field_aktual,
                                                       field_status):
    menus = {'1': _menu(**{kunci: None}), '2': _menu()}
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil[field_aktual] is None
    assert hasil[field_status] == 'sebagian'
    assert hasil['status_energi'] == 'lengkap'
    RingkasanNutrisiHarian(**hasil)


def test_sesi_kosong_tidak_menjadi_nol_dan_tidak_lengkap():
    menus = {'1': _menu()}
    hasil = _summary(menus, [_sesi('1'), _sesi(paket=False)])
    for field in ('aktual_energi_kcal', 'aktual_protein_g',
                  'aktual_karbohidrat_g', 'aktual_lemak_g',
                  'aktual_serat_g'):
        assert hasil[field] is None
    for status in ('status_energi', 'status_protein', 'status_karbohidrat',
                   'status_lemak', 'status_serat'):
        assert hasil[status] == 'sebagian'
    RingkasanNutrisiHarian(**hasil)


def test_semua_sesi_kosong_menghasilkan_tidak_tersedia():
    hasil = _summary({}, [_sesi(paket=False), _sesi(paket=False)])
    for field in ('aktual_energi_kcal', 'aktual_protein_g',
                  'aktual_karbohidrat_g', 'aktual_lemak_g',
                  'aktual_serat_g'):
        assert hasil[field] is None
    for status in ('status_energi', 'status_protein', 'status_karbohidrat',
                   'status_lemak', 'status_serat'):
        assert hasil[status] == 'tidak_tersedia'
    RingkasanNutrisiHarian(**hasil)


def test_menu_sama_di_beberapa_sesi_dihitung_sesuai_kemunculan():
    menus = {'7': _menu(kalori=100.0)}
    hasil = _summary(menus, [_sesi('7'), _sesi('7')])
    assert hasil['aktual_energi_kcal'] == pytest.approx(642.0)
    assert hasil['status_energi'] == 'lengkap'


def test_target_tidak_tersedia_tidak_menghasilkan_persentase():
    menus = {'1': _menu()}
    hasil = _summary(menus, [_sesi('1')], target_e=None, target_p=0.0)
    assert hasil['aktual_energi_kcal'] == pytest.approx(321.0)
    assert hasil['target_energi_harian_kcal'] is None
    assert hasil['target_protein_harian_g'] is None
    assert hasil['persen_energi'] is None
    assert hasil['persen_protein'] is None
    assert hasil['status_energi'] == 'lengkap'
    RingkasanNutrisiHarian(**hasil)


@pytest.mark.parametrize('faktor', [1.0, 2.0, 3.21])
def test_faktor_valid_diterapkan_sekali(faktor):
    menus = {'1': _menu(kalori=100.0, protein=10.0, karbohidrat=20.0,
                        lemak=5.0, serat=2.0)}
    hasil = _summary(menus, [_sesi('1')], faktor=faktor,
                     target_e=100.0, target_p=10.0)
    assert hasil['aktual_energi_kcal'] == pytest.approx(round(100.0 * faktor, 2))
    assert hasil['aktual_protein_g'] == pytest.approx(round(10.0 * faktor, 2))


@pytest.mark.parametrize('faktor', [0, -1, float('nan'), float('inf'), None])
def test_faktor_invalid_ditolak(faktor):
    with pytest.raises(ValueError, match='faktor'):
        _summary({'1': _menu()}, [_sesi('1')], faktor=faktor)


def test_selingan_dihitung_dari_waktu_makan_bukan_rencana_selingan():
    # Helper hanya menerima waktu_makan; sesi selingan pagi/sore adalah sesi
    # biasa, sehingga tidak ada jalur kedua yang dapat menggandakan nutrisi.
    menus = {'1': _menu(), '2': _menu(kalori=50.0, protein=5.0,
                                      karbohidrat=10.0, lemak=2.0, serat=1.0)}
    sessions = [
        {'slot': 'sarapan', 'paket': [{'recipe_id': '1'}]},
        {'slot': 'selingan_pagi', 'paket': [{'recipe_id': '2'}]},
        {'slot': 'makan_siang', 'paket': [{'recipe_id': '1'}]},
        {'slot': 'selingan_sore', 'paket': [{'recipe_id': '2'}]},
        {'slot': 'makan_malam', 'paket': [{'recipe_id': '1'}]},
    ]
    hasil = _summary(menus, sessions)
    # 3 menu 1 + 2 menu 2 = energi 400 per ekuivalen → 1284 keluarga.
    assert hasil['aktual_energi_kcal'] == pytest.approx(1284.0)
    assert hasil['status_energi'] == 'lengkap'


def test_marker_energi_dengan_nilai_numerik_non_null_tidak_dipakai():
    menus = {
        '1': _menu(kalori=999.0, gizi_tidak_tersedia=('kalori',)),
        '2': _menu(kalori=100.0),
    }
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil['aktual_energi_kcal'] is None
    assert hasil['status_energi'] == 'sebagian'
    assert hasil['status_protein'] == 'lengkap'
    assert hasil['aktual_protein_g'] == pytest.approx(64.2)


def test_marker_protein_dengan_nilai_numerik_non_null_tidak_dipakai():
    menus = {
        '1': _menu(protein=50.0, gizi_tidak_tersedia=('protein',)),
        '2': _menu(protein=10.0),
    }
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil['aktual_protein_g'] is None
    assert hasil['status_protein'] == 'sebagian'
    assert hasil['persen_protein'] is None
    assert hasil['status_energi'] == 'lengkap'
    assert hasil['aktual_energi_kcal'] == pytest.approx(642.0)


def test_marker_beberapa_nutrien_dievaluasi_independen():
    menus = {
        '1': _menu(kalori=999.0, protein=77.0,
                   gizi_tidak_tersedia=('kalori', 'protein')),
        '2': _menu(),
    }
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil['aktual_energi_kcal'] is None
    assert hasil['status_energi'] == 'sebagian'
    assert hasil['aktual_protein_g'] is None
    assert hasil['status_protein'] == 'sebagian'
    assert hasil['status_karbohidrat'] == 'lengkap'
    assert hasil['aktual_karbohidrat_g'] == pytest.approx(128.4)
    assert hasil['status_lemak'] == 'lengkap'
    assert hasil['status_serat'] == 'lengkap'


def test_nilai_nol_tanpa_marker_tetap_nol_dan_lengkap():
    menus = {'1': _menu(kalori=0.0), '2': _menu(kalori=0.0)}
    hasil = _summary(menus, [_sesi('1'), _sesi('2')])
    assert hasil['aktual_energi_kcal'] == 0.0
    assert hasil['status_energi'] == 'lengkap'
    assert hasil['persen_energi'] == 0.0


def test_marker_dan_null_kombinasi_konsisten():
    menus = {
        'null_tanpa_marker': _menu(kalori=None),
        'numerik_dengan_marker': _menu(kalori=999.0,
                                       gizi_tidak_tersedia=('kalori',)),
        'nol_tanpa_marker': _menu(kalori=0.0),
        'numerik_tanpa_marker': _menu(kalori=50.0),
    }
    sessions = [_sesi(name) for name in menus]
    hasil = _summary(menus, sessions)
    assert hasil['aktual_energi_kcal'] is None
    assert hasil['status_energi'] == 'sebagian'
    assert hasil['aktual_protein_g'] == pytest.approx(
        round(10.0 * 4 * 3.21, 2))
    assert hasil['status_protein'] == 'lengkap'
