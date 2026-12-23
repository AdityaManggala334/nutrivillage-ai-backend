"""Uji integrasi kontrak kualitas data di importer (Stage 5B.2A.2.4)."""
from __future__ import annotations

import copy
import csv
import io
import os
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("SEED_DEMO_ACCOUNTS", "0")

from app.db.session import Base  # noqa: E402
import app.models  # noqa: F401,E402
from app.models.catalog import (  # noqa: E402
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact, Region,
    SeasonalAvailability,
)
from app.models.enums import LocalLevel, PriceStatus, SeasonalStatus  # noqa: E402
from app.models.price import Price  # noqa: E402
from app.models.recipe import Recipe, RecipeIngredient  # noqa: E402
from app.services import nutrition_status as ns  # noqa: E402
from app.services.dataset_import import DatasetTidakValid, impor_teks  # noqa: E402

HEADER = {
    '01_menu_komponen': [
        'menu_id', 'nama_menu', 'tipe', 'kategori', 'porsi_gram',
        'gram_edible_porsi', 'sumber_resep', 'deskripsi'],
    '02_bahan_gizi': [
        'gizi_id', 'nama_bahan', 'nama_normal', 'kategori_bahan', 'asal_data',
        'kalori_kcal', 'protein_g', 'karbohidrat_g', 'lemak_total_g', 'serat_g',
        'gula_g', 'natrium_mg', 'kalsium_mg', 'besi_mg', 'vitamin_c_mg',
        'vitamin_a_rae_mcg', 'bdd_percent'],
    '03_resep_komponen': [
        'menu_id', 'bahan_id', 'gizi_id', 'nama_bahan', 'jumlah_g', 'satuan',
        'kelompok'],
    '04_harga_pangan': [
        'bahan_id', 'nama_bahan', 'harga_per_kg', 'satuan', 'wilayah',
        'tanggal_data', 'sumber', 'status_verifikasi', 'catatan'],
    '06_musim_pangan': ['nama_bahan', 'bulan_musim', 'sumber'],
    '07_alergen_bahan': ['nama_bahan', 'alergen', 'keterangan'],
}


def _baris():
    return {
        '01_menu_komponen': [
            {'menu_id': 'M001', 'nama_menu': 'Menu Uji', 'tipe': 'hidangan',
             'kategori': 'olahan_nasi', 'porsi_gram': '250',
             'gram_edible_porsi': '', 'sumber_resep': 'Resep Asli',
             'deskripsi': 'Deskripsi uji'},
        ],
        '02_bahan_gizi': [
            {'gizi_id': 'G0001', 'nama_bahan': 'Bahan Nol',
             'nama_normal': 'bahan nol', 'kategori_bahan': 'serealia',
             'asal_data': 'TKPI Indonesia', 'kalori_kcal': '0.0',
             'protein_g': '', 'karbohidrat_g': '10', 'lemak_total_g': '0',
             'serat_g': '', 'gula_g': '', 'natrium_mg': '', 'kalsium_mg': '1',
             'besi_mg': '', 'vitamin_c_mg': '', 'vitamin_a_rae_mcg': '',
             'bdd_percent': ''},
            {'gizi_id': 'G0002', 'nama_bahan': 'Bahan Kosong',
             'nama_normal': 'bahan kosong', 'kategori_bahan': 'sayur',
             'asal_data': 'USDA Global', 'kalori_kcal': '',
             'protein_g': '2.5', 'karbohidrat_g': '', 'lemak_total_g': '',
             'serat_g': '', 'gula_g': '', 'natrium_mg': '', 'kalsium_mg': '',
             'besi_mg': '', 'vitamin_c_mg': '', 'vitamin_a_rae_mcg': '',
             'bdd_percent': ''},
            {'gizi_id': 'G0003', 'nama_bahan': 'Santan Uji',
             'nama_normal': 'santan uji', 'kategori_bahan': 'lemak',
             'asal_data': 'TKPI Indonesia', 'kalori_kcal': '50',
             'protein_g': '1', 'karbohidrat_g': '2', 'lemak_total_g': '5',
             'serat_g': '', 'gula_g': '', 'natrium_mg': '', 'kalsium_mg': '',
             'besi_mg': '', 'vitamin_c_mg': '', 'vitamin_a_rae_mcg': '',
             'bdd_percent': '100'},
        ],
        '03_resep_komponen': [
            {'menu_id': 'M001', 'bahan_id': 'B001', 'gizi_id': 'G0001',
             'nama_bahan': 'Bahan Nol', 'jumlah_g': '100', 'satuan': 'g',
             'kelompok': 'bahan_pangan'},
            {'menu_id': 'M001', 'bahan_id': 'B002', 'gizi_id': 'G0002',
             'nama_bahan': 'Bahan Kosong', 'jumlah_g': '50', 'satuan': 'g',
             'kelompok': 'bahan_pangan'},
            {'menu_id': 'M001', 'bahan_id': 'B003', 'gizi_id': 'G0003',
             'nama_bahan': 'Santan Uji', 'jumlah_g': '200', 'satuan': 'ml',
             'kelompok': 'bahan_pangan'},
        ],
        '04_harga_pangan': [
            {'bahan_id': 'B001', 'nama_bahan': 'Bahan Nol',
             'harga_per_kg': '10000', 'satuan': 'kg', 'wilayah': 'Madiun',
             'tanggal_data': '2026-01-15', 'sumber': 'SP2KP',
             'status_verifikasi': 'terverifikasi',
             'catatan': 'status_harga=lokal_madiun'},
            {'bahan_id': 'B002', 'nama_bahan': 'Bahan Kosong',
             'harga_per_kg': '20000', 'satuan': 'kg', 'wilayah': 'Jawa Timur',
             'tanggal_data': '2026-01-16', 'sumber': 'Survei',
             'status_verifikasi': 'asumsi_awal', 'catatan': 'status_harga=jatim'},
            {'bahan_id': 'B003', 'nama_bahan': 'Santan Uji',
             'harga_per_kg': '30000', 'satuan': 'liter',
             'wilayah': 'Jawa Timur', 'tanggal_data': '2026-01-17',
             'sumber': 'Survei', 'status_verifikasi': 'terverifikasi',
             'catatan': 'status_harga=survei_lapangan_jatim'},
        ],
        '06_musim_pangan': [
            {'nama_bahan': 'Bahan Nol', 'bulan_musim': '1;2;3',
             'sumber': 'Kalender Musim Uji'},
        ],
        '07_alergen_bahan': [
            {'nama_bahan': 'Bahan Nol', 'alergen': 'kedelai;kacang',
             'keterangan': 'Uji'},
            {'nama_bahan': 'Bahan Kosong', 'alergen': '',
             'keterangan': 'Kosong sengaja'},
            {'nama_bahan': 'Santan Uji', 'alergen': 'kelapa',
             'keterangan': 'Uji'},
        ],
    }


def _csv(header, rows):
    buf = io.StringIO()
    penulis = csv.DictWriter(buf, fieldnames=header)
    penulis.writeheader()
    penulis.writerows(rows)
    return buf.getvalue()


def _isi(rows=None):
    rows = copy.deepcopy(rows or _baris())
    return {logis: _csv(HEADER[logis], daftar)
            for logis, daftar in rows.items()}


@contextmanager
def _sesi():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False,
                           expire_on_commit=False)
    with Session() as session:
        yield session


def _bahan(db, kode):
    return db.scalar(select(Ingredient).where(Ingredient.code == kode))


def _gizi(db, kode):
    bahan = _bahan(db, kode)
    return db.scalar(select(NutritionFact).where(
        NutritionFact.ingredient_id == bahan.id))


def _resep(db, kode='M001'):
    return db.scalar(select(Recipe).where(Recipe.code == kode))


def _ri(db, nama):
    return db.scalar(select(RecipeIngredient).where(
        RecipeIngredient.name == nama))


def _harga(db, kode):
    bahan = _bahan(db, kode)
    return list(db.scalars(select(Price).where(
        Price.ingredient_id == bahan.id).order_by(Price.id)))


def _lokal(db, kode):
    bahan = _bahan(db, kode)
    region = db.scalar(select(Region).where(Region.name == 'Kabupaten Madiun'))
    return db.scalar(select(LocalAvailability).where(
        LocalAvailability.ingredient_id == bahan.id,
        LocalAvailability.region_id == region.id))


def _musim(db, kode, bulan):
    bahan = _bahan(db, kode)
    return db.scalar(select(SeasonalAvailability).where(
        SeasonalAvailability.ingredient_id == bahan.id,
        SeasonalAvailability.month == bulan))


def _alergen(db, kode):
    bahan = _bahan(db, kode)
    return list(db.scalars(select(IngredientAllergen).where(
        IngredientAllergen.ingredient_id == bahan.id)
        .order_by(IngredientAllergen.token)))


def _tandai_terverifikasi(db):
    b1 = _bahan(db, 'B001')
    b1.condition = 'mentah'
    b1.identity_status = 'jelas'
    b1.density_g_per_ml = 1.0
    b1.data_status = 'verified'

    g1 = _gizi(db, 'B001')
    g1.data_status = 'verified'
    g1.value_status = dict(g1.value_status)
    g1.value_status['calories'] = {
        'status': 'verified', 'source_ref': 'TKPI-2017-001'}
    g1.estimation_method = 'metode uji'

    resep = _resep(db)
    resep.net_weight_g = 500
    resep.cooked_weight_g = 400
    resep.data_status = 'verified'

    ri_g = _ri(db, 'Bahan Nol')
    ri_g.weight_gross_g = 120
    ri_g.weight_net_g = 100
    ri_g.cooking_method = 'kukus'
    ri_g.data_status = 'verified'

    ri_ml = _ri(db, 'Santan Uji')
    ri_ml.data_status = 'verified'

    harga = _harga(db, 'B001')[0]
    harga.data_status = 'verified'
    harga.price_basis = 'gross'
    harga.package_size = 1.0
    harga.package_unit = 'kg'

    lokal = _lokal(db, 'B001')
    lokal.data_status = 'verified'

    musim = _musim(db, 'B001', 1)
    musim.data_status = 'verified'

    kedelai = db.scalar(select(IngredientAllergen).where(
        IngredientAllergen.ingredient_id == b1.id,
        IngredientAllergen.token == 'kedelai'))
    kedelai.status = 'terverifikasi'
    kedelai.data_status = 'verified'

    # Metadata yang tidak boleh hilang saat kolom sumber dikosongkan.
    b2 = _bahan(db, 'B002')
    b2.condition = 'kering'
    b2.data_status = 'verified'
    g2 = _gizi(db, 'B002')
    g2.data_status = 'verified'
    harga2 = _harga(db, 'B002')[0]
    harga2.data_status = 'verified'
    harga2.price_basis = 'gross'
    lokal2 = _lokal(db, 'B002')
    lokal2.data_status = 'verified'
    db.commit()


# -------------------------------------------------------------- A. impor baru
def test_impor_baru_mengisi_status_dan_metadata():
    with _sesi() as db:
        laporan = impor_teks(db, _isi(), region_nama='Kabupaten Madiun')
        assert not laporan['error']

        b1 = _bahan(db, 'B001')
        assert b1.data_status == 'unverified'
        assert b1.source_data == 'TKPI Indonesia'
        assert b1.condition is None and b1.identity_status is None
        assert b1.density_g_per_ml is None

        g1 = _gizi(db, 'B001')
        assert float(g1.calories) == 0.0, 'nol eksplisit tidak boleh jadi NULL'
        assert g1.protein is None, 'sel kosong harus NULL, bukan 0'
        assert float(g1.bdd_percent) == 100.0
        assert g1.data_status == 'unverified'
        assert g1.source == 'TKPI Indonesia'
        assert g1.details['gizi_id'] == 'G0001'
        status1 = ns.status_efektif(
            'calories', {k: getattr(g1, k) for k in ns.NUTRIEN},
            g1.value_status)
        assert status1 == 'unverified'
        assert g1.value_status['calories']['source_ref'] == \
            'TKPI Indonesia:G0001'
        assert g1.value_status['protein']['status'] == 'unknown'
        assert 'source_ref' not in g1.value_status['protein']
        assert g1.value_status['bdd_percent']['status'] == 'unverified'
        for k in ns.NUTRIEN:
            if k == 'bdd_percent':
                continue
            if getattr(g1, k) is None:
                assert g1.value_status[k]['status'] == 'unknown', k
            else:
                assert g1.value_status[k]['status'] == 'unverified', k

        g2 = _gizi(db, 'B002')
        assert g2.calories is None
        assert float(g2.protein) == 2.5
        assert g2.value_status['calories']['status'] == 'unknown'
        assert 'source_ref' not in g2.value_status['calories']
        assert g2.value_status['protein']['status'] == 'unverified'
        assert g2.value_status['protein']['source_ref'] == \
            'USDA Global:G0002'
        assert g2.details['gizi_id'] == 'G0002'

        resep = _resep(db)
        assert resep.source_recipe == 'Resep Asli'
        assert float(resep.portion_weight_g) == 250.0
        assert resep.data_status == 'unverified'
        assert resep.net_weight_g is None and resep.cooked_weight_g is None
        assert resep.servings == 4  # perilaku lama; target servings=1 dicatat

        ri_g = _ri(db, 'Bahan Nol')
        assert ri_g.unit == 'g' and ri_g.original_unit == 'g'
        assert ri_g.data_status == 'unverified'
        assert float(ri_g.estimated_price) == 1000.0
        ri_ml = _ri(db, 'Santan Uji')
        assert ri_ml.unit == 'ml' and ri_ml.original_unit == 'ml'
        assert float(ri_ml.quantity) == 200.0
        assert float(ri_ml.estimated_price) == 6000.0
        assert ri_ml.data_status == 'unverified'

        harga1 = _harga(db, 'B001')
        assert len(harga1) == 1
        assert harga1[0].status == PriceStatus.APPROVED
        assert harga1[0].data_status == 'verified'
        assert harga1[0].source == 'SP2KP'
        assert harga1[0].recorded_date == date(2026, 1, 15)
        assert harga1[0].unit == 'kg'
        assert harga1[0].price_basis is None
        assert harga1[0].package_size is None and harga1[0].package_unit is None
        assert _harga(db, 'B002')[0].data_status == 'unverified'

        lokal1 = _lokal(db, 'B001')
        assert lokal1.level == LocalLevel.ABUNDANT
        assert lokal1.source == 'SP2KP'
        assert lokal1.data_status == 'unverified'
        assert lokal1.data_status != lokal1.level.value
        assert _lokal(db, 'B002').level == LocalLevel.AVAILABLE
        assert _lokal(db, 'B002').data_status == 'estimated'
        assert _lokal(db, 'B003').data_status == 'estimated'
        assert b1.is_local is True

        m1 = _musim(db, 'B001', 1)
        assert m1.status == SeasonalStatus.IN_SEASON
        assert m1.source == 'Kalender Musim Uji'
        assert m1.data_status == 'unverified'
        m4 = _musim(db, 'B001', 4)
        assert m4.status == SeasonalStatus.OFF_SEASON
        assert m4.data_status == 'estimated'
        assert 'komplemen bulan_musim' in m4.source
        assert db.scalar(select(func.count()).select_from(SeasonalAvailability)
                         .where(SeasonalAvailability.ingredient_id == b1.id)) == 12

        al1 = _alergen(db, 'B001')
        assert {a.token for a in al1} == {'kedelai', 'kacang'}
        assert all(a.status == 'kandidat' and a.source == '07_alergen_bahan'
                   and a.data_status == 'unverified' for a in al1)
        assert set(b1.allergens) == {'kedelai', 'kacang'}
        assert {a.token for a in _alergen(db, 'B003')} == {'kelapa'}


# ------------------------------------------- B. preservasi impor ulang identik
def test_impor_ulang_identik_mempertahankan_metadata_tanpa_duplikasi():
    with _sesi() as db:
        impor_teks(db, _isi(), region_nama='Kabupaten Madiun')
        _tandai_terverifikasi(db)

        jumlah = lambda model: db.scalar(select(func.count()).select_from(model))
        awal = {m.__name__: jumlah(m) for m in (
            Ingredient, NutritionFact, Recipe, RecipeIngredient, Price,
            SeasonalAvailability, LocalAvailability, IngredientAllergen)}

        laporan = impor_teks(db, _isi(), region_nama='Kabupaten Madiun')
        assert not laporan['error']
        db.expire_all()

        assert {m.__name__: jumlah(m) for m in (
            Ingredient, NutritionFact, Recipe, RecipeIngredient, Price,
            SeasonalAvailability, LocalAvailability, IngredientAllergen)} == awal
        assert jumlah(Price) == 3

        b1 = _bahan(db, 'B001')
        assert b1.condition == 'mentah'
        assert b1.identity_status == 'jelas'
        assert float(b1.density_g_per_ml) == 1.0
        assert b1.data_status == 'verified'
        assert b1.source_data == 'TKPI Indonesia'

        g1 = _gizi(db, 'B001')
        assert g1.data_status == 'verified'
        assert g1.value_status['calories'] == {
            'status': 'verified', 'source_ref': 'TKPI-2017-001'}
        assert g1.estimation_method == 'metode uji'

        resep = _resep(db)
        assert resep.data_status == 'verified'
        assert float(resep.net_weight_g) == 500.0
        assert float(resep.cooked_weight_g) == 400.0
        assert resep.source_recipe == 'Resep Asli'

        ri_g = _ri(db, 'Bahan Nol')
        assert ri_g.data_status == 'verified'
        assert float(ri_g.weight_gross_g) == 120.0
        assert float(ri_g.weight_net_g) == 100.0
        assert ri_g.cooking_method == 'kukus'

        ri_ml = _ri(db, 'Santan Uji')
        assert ri_ml.unit == 'ml' and ri_ml.original_unit == 'ml'
        assert ri_ml.data_status == 'verified'

        harga1 = _harga(db, 'B001')[0]
        assert harga1.data_status == 'verified'
        assert harga1.price_basis == 'gross'
        assert float(harga1.package_size) == 1.0
        assert harga1.package_unit == 'kg'

        assert _lokal(db, 'B001').data_status == 'verified'
        assert _musim(db, 'B001', 1).data_status == 'verified'

        kedelai = next(a for a in _alergen(db, 'B001')
                       if a.token == 'kedelai')
        assert kedelai.status == 'terverifikasi'
        assert kedelai.data_status == 'verified'

        # Status yang belum terverifikasi tidak naik otomatis.
        assert _gizi(db, 'B003').data_status == 'unverified'
        assert _lokal(db, 'B003').data_status == 'estimated'
        assert _musim(db, 'B001', 4).data_status == 'estimated'
        kacang = next(a for a in _alergen(db, 'B001') if a.token == 'kacang')
        assert kacang.status == 'kandidat' and kacang.data_status == 'unverified'


# ------------------------------------------- C. perubahan menurunkan klaim
def test_impor_ulang_setelah_perubahan_menurunkan_klaim_dan_menjaga_metadata():
    with _sesi() as db:
        impor_teks(db, _isi(), region_nama='Kabupaten Madiun')
        _tandai_terverifikasi(db)

        rows = _baris()
        g = {r['gizi_id']: r for r in rows['02_bahan_gizi']}
        g['G0001']['kalori_kcal'] = '10.0'
        g['G0001']['asal_data'] = 'USDA Global'
        g['G0002']['asal_data'] = ''  # kolom sumber kosong

        menu = rows['01_menu_komponen'][0]
        menu['sumber_resep'] = ''
        menu['porsi_gram'] = '300'

        ri = {r['bahan_id']: r for r in rows['03_resep_komponen']}
        ri['B001']['jumlah_g'] = '120'
        ri['B003']['satuan'] = ''  # satuan kosong tidak boleh jadi gram

        harga = {r['bahan_id']: r for r in rows['04_harga_pangan']}
        harga['B001']['harga_per_kg'] = '10500'
        harga['B001']['sumber'] = 'Survei Baru'
        harga['B001']['status_verifikasi'] = 'asumsi_awal'
        harga['B001']['catatan'] = 'status_harga=jatim'
        harga['B002']['sumber'] = ''
        harga['B002']['status_verifikasi'] = 'asumsi_awal'

        musim = rows['06_musim_pangan'][0]
        musim['bulan_musim'] = '1;2'
        musim['sumber'] = ''

        alergen = {r['nama_bahan']: r for r in rows['07_alergen_bahan']}
        alergen['Bahan Nol']['alergen'] = 'kedelai'

        laporan = impor_teks(db, _isi(rows), region_nama='Kabupaten Madiun')
        assert not laporan['error']
        db.expire_all()

        b1 = _bahan(db, 'B001')
        assert b1.data_status == 'unverified'
        assert b1.source_data == 'USDA Global'
        assert b1.condition == 'mentah'
        assert b1.identity_status == 'jelas'
        assert float(b1.density_g_per_ml) == 1.0

        g1 = _gizi(db, 'B001')
        assert float(g1.calories) == 10.0
        assert g1.data_status == 'unverified'
        assert g1.value_status['calories']['status'] == 'unverified'
        assert g1.value_status['calories']['source_ref'] == \
            'USDA Global:G0001'
        assert g1.estimation_method is None
        assert g1.details['gizi_id'] == 'G0001'

        resep = _resep(db)
        assert resep.data_status == 'unverified'
        assert resep.source_recipe == 'Resep Asli'
        assert float(resep.portion_weight_g) == 300.0
        assert float(resep.net_weight_g) == 500.0
        assert float(resep.cooked_weight_g) == 400.0

        ri_g = _ri(db, 'Bahan Nol')
        assert ri_g.data_status == 'unverified'
        assert float(ri_g.quantity) == 120.0
        assert float(ri_g.weight_gross_g) == 120.0
        assert float(ri_g.weight_net_g) == 100.0
        assert ri_g.cooking_method == 'kukus'

        ri_ml = _ri(db, 'Santan Uji')
        assert ri_ml.unit == 'ml' and ri_ml.original_unit == 'ml'
        assert float(ri_ml.quantity) == 200.0
        assert ri_ml.data_status == 'verified'

        harga1 = _harga(db, 'B001')
        assert len(harga1) == 2
        lama, baru = harga1
        assert float(lama.price) == 10000.0
        assert lama.data_status == 'verified'
        assert lama.price_basis == 'gross'
        assert float(lama.package_size) == 1.0
        assert lama.package_unit == 'kg'
        assert float(baru.price) == 10500.0
        assert baru.status == PriceStatus.APPROVED
        assert baru.data_status == 'unverified'
        assert baru.source == 'Survei Baru'

        # B002: sumber dikosongkan, harga sama -> seluruh metadata lama tetap.
        b2 = _bahan(db, 'B002')
        assert b2.data_status == 'verified' and b2.condition == 'kering'
        assert b2.source_data == 'USDA Global'
        g2 = _gizi(db, 'B002')
        assert g2.data_status == 'verified'
        assert g2.value_status['protein']['status'] == 'unverified'
        harga2 = _harga(db, 'B002')
        assert len(harga2) == 1
        assert harga2[0].data_status == 'verified'
        assert harga2[0].source == 'Survei'
        assert harga2[0].price_basis == 'gross'
        lokal2 = _lokal(db, 'B002')
        assert lokal2.data_status == 'verified'
        assert lokal2.source == 'Survei'

        lokal1 = _lokal(db, 'B001')
        assert lokal1.level == LocalLevel.AVAILABLE
        assert lokal1.source == 'Survei Baru'
        assert lokal1.data_status == 'estimated'

        m1 = _musim(db, 'B001', 1)
        assert m1.status == SeasonalStatus.IN_SEASON
        assert m1.source == 'Kalender Musim Uji'
        assert m1.data_status == 'verified'
        m3 = _musim(db, 'B001', 3)
        assert m3.status == SeasonalStatus.OFF_SEASON
        assert m3.source == 'Kalender Musim Uji'
        assert m3.data_status == 'estimated'

        al1 = _alergen(db, 'B001')
        assert {a.token for a in al1} == {'kedelai'}
        kedelai = al1[0]
        assert kedelai.status == 'kandidat'
        assert kedelai.data_status == 'unverified'
        assert b1.allergens == ['kedelai']


# ------------------------------------------------------- D. rollback transaksi
def test_validasi_gagal_melaporkan_baris_kolom_dan_rollback():
    with _sesi() as db:
        impor_teks(db, _isi(), region_nama='Kabupaten Madiun')
        g1 = _gizi(db, 'B001')
        g1.value_status = {'calories': {'status': 'verified'}}
        db.commit()

        rows = _baris()
        rows['02_bahan_gizi'].append({
            'gizi_id': 'G0004', 'nama_bahan': 'Bahan Baru',
            'nama_normal': 'bahan baru', 'kategori_bahan': 'serealia',
            'asal_data': 'TKPI Indonesia', 'kalori_kcal': '20',
            'protein_g': '1', 'karbohidrat_g': '', 'lemak_total_g': '',
            'serat_g': '', 'gula_g': '', 'natrium_mg': '', 'kalsium_mg': '',
            'besi_mg': '', 'vitamin_c_mg': '', 'vitamin_a_rae_mcg': '',
            'bdd_percent': ''})
        rows['04_harga_pangan'].append({
            'bahan_id': 'B000', 'nama_bahan': 'Bahan Baru',
            'harga_per_kg': '5000', 'satuan': 'kg', 'wilayah': 'Madiun',
            'tanggal_data': '2026-01-18', 'sumber': 'SP2KP',
            'status_verifikasi': 'asumsi_awal', 'catatan': ''})

        with pytest.raises(DatasetTidakValid) as info:
            impor_teks(db, _isi(rows), region_nama='Kabupaten Madiun')
        pesan = str(info.value)
        assert '02_bahan_gizi' in pesan
        assert 'baris 2' in pesan
        assert 'kolom value_status' in pesan

        db.expire_all()
        assert db.scalar(select(Ingredient).where(
            Ingredient.code == 'B000')) is None
        assert db.scalar(select(func.count()).select_from(Ingredient)) == 3
        assert db.scalar(select(func.count()).select_from(NutritionFact)) == 3
        assert _bahan(db, 'B001').name == 'Bahan Nol'
