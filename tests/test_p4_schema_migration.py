"""Uji schema & migrasi kualitas data ketersediaan (Stage 5B.2A.2.3)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db.session import Base  # noqa: E402
import app.models  # noqa: F401,E402
from app.models import enums  # noqa: E402
from app.models.catalog import (  # noqa: E402
    LocalAvailability, SeasonalAvailability,
)
from app.services import nutrition_status as ns  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    'mig4', ROOT / 'scripts' / 'migrate_p4_data_quality_schema.py')
mig4 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig4)

# Skema lama: seperti database sebelum Tahap 4.
DDL = """
CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE regions (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE local_availability (
  id INTEGER NOT NULL PRIMARY KEY,
  ingredient_id INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
  region_id INTEGER NOT NULL REFERENCES regions(id) ON DELETE CASCADE,
  level VARCHAR(9) NOT NULL DEFAULT 'available',
  source VARCHAR(150),
  CONSTRAINT uq_local_ingredient_region UNIQUE (ingredient_id, region_id)
);
CREATE INDEX ix_local_availability_ingredient_id
  ON local_availability (ingredient_id);
CREATE INDEX ix_local_availability_region_id
  ON local_availability (region_id);
CREATE TABLE seasonal_availability (
  id INTEGER NOT NULL PRIMARY KEY,
  ingredient_id INTEGER NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
  month INTEGER NOT NULL,
  status VARCHAR(10) NOT NULL DEFAULT 'in_season',
  CONSTRAINT uq_seasonal_ingredient_month UNIQUE (ingredient_id, month)
);
CREATE INDEX ix_seasonal_availability_ingredient_id
  ON seasonal_availability (ingredient_id);
INSERT INTO ingredients (id, name) VALUES (1, 'Beras'), (2, 'Tempe');
INSERT INTO regions (id, name) VALUES (1, 'Kabupaten Madiun');
INSERT INTO local_availability (id, ingredient_id, region_id, level, source)
  VALUES (1, 1, 1, 'abundant', 'survei_lapangan'),
         (2, 2, 1, 'limited', NULL);
INSERT INTO seasonal_availability (id, ingredient_id, month, status)
  VALUES (1, 1, 1, 'in_season'),
         (2, 1, 2, 'shoulder'),
         (3, 1, 3, 'off_season');
"""


def _db_lama(tmp_path, nama='p4.db'):
    path = tmp_path / nama
    engine = create_engine(f'sqlite:///{path}')
    with engine.begin() as conn:
        for stmt in DDL.strip().split(';'):
            if stmt.strip():
                conn.exec_driver_sql(stmt)
    return path, engine


def _run(path, monkeypatch, *arg):
    monkeypatch.setattr(sys, 'argv',
                        ['mig4', '--url', f'sqlite:///{path}', *arg])
    return mig4.main()


def _kolom(engine, tabel):
    return {c['name']: c for c in inspect(engine).get_columns(tabel)}


def _baris_lokal(engine):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(
            'SELECT id, ingredient_id, region_id, level, source '
            'FROM local_availability ORDER BY id')).fetchall()]


def _baris_musim(engine):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(
            'SELECT id, ingredient_id, month, status '
            'FROM seasonal_availability ORDER BY id')).fetchall()]


# --------------------------------------------------------------- A. Schema
def test_model_memiliki_kolom_kualitas_ketersediaan():
    lokal = {c.name for c in LocalAvailability.__table__.columns}
    musim = {c.name for c in SeasonalAvailability.__table__.columns}
    assert 'data_status' in lokal and 'source' in lokal
    assert {'source', 'data_status'} <= musim
    assert LocalAvailability.__table__.c.data_status.nullable is True
    assert SeasonalAvailability.__table__.c.source.nullable is True
    assert SeasonalAvailability.__table__.c.data_status.nullable is True


def test_kosakata_ketersediaan_diperluas_tanpa_menggabung_kualitas():
    assert {s.value for s in enums.LocalLevel} == {
        'abundant', 'available', 'limited', 'not_available', 'unknown'}
    assert {s.value for s in enums.SeasonalStatus} == {
        'in_season', 'shoulder', 'off_season', 'unknown'}
    assert 'not_available' not in {s.value for s in enums.SeasonalStatus}
    assert enums.LocalLevel is not enums.DataStatus
    assert enums.SeasonalStatus is not enums.DataStatus
    assert enums.SeasonalStatus.OFF_SEASON.value != \
        enums.DataStatus.NOT_AVAILABLE.value


def test_tidak_ada_kolom_duplikat(tmp_path):
    path = tmp_path / 'fresh.db'
    fresh = create_engine(f'sqlite:///{path}')
    Base.metadata.create_all(fresh)
    for t in inspect(fresh).get_table_names():
        nama = [c['name'] for c in inspect(fresh).get_columns(t)]
        assert len(nama) == len(set(nama)), f'{t} punya kolom duplikat'


def test_schema_sqlite_sesuai_model(tmp_path, monkeypatch):
    path, _ = _db_lama(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    mig = create_engine(f'sqlite:///{path}')

    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    Base.metadata.create_all(fresh)

    for t in ('local_availability', 'seasonal_availability'):
        a = {c['name']: (str(c['type']).upper(), bool(c['nullable']))
             for c in inspect(mig).get_columns(t)}
        b = {c['name']: (str(c['type']).upper(), bool(c['nullable']))
             for c in inspect(fresh).get_columns(t)}
        assert a == b, f'{t} berbeda dari model'


def test_kolom_baru_nullable_dan_tanpa_default_status(tmp_path):
    path, _ = _db_lama(tmp_path)
    mp = pytest.MonkeyPatch()
    try:
        assert _run(path, mp, '--apply') == 0
    finally:
        mp.undo()
    engine = create_engine(f'sqlite:///{path}')
    lokal = _kolom(engine, 'local_availability')
    musim = _kolom(engine, 'seasonal_availability')
    assert lokal['data_status']['nullable'] is True
    assert lokal['data_status']['default'] is None
    assert musim['source']['nullable'] is True
    assert musim['source']['default'] is None
    assert musim['data_status']['nullable'] is True
    assert musim['data_status']['default'] is None
    # Data lama tidak diisi status otomatis.
    with engine.connect() as conn:
        assert conn.execute(text(
            'SELECT count(*) FROM local_availability '
            'WHERE data_status IS NOT NULL')).scalar() == 0
        assert conn.execute(text(
            'SELECT count(*) FROM seasonal_availability '
            'WHERE data_status IS NOT NULL OR source IS NOT NULL')).scalar() == 0


def test_json_value_status_per_nutrien_tersimpan(tmp_path):
    path, _ = _db_lama(tmp_path)
    mp = pytest.MonkeyPatch()
    try:
        assert _run(path, mp, '--apply') == 0
    finally:
        mp.undo()
    engine = create_engine(f'sqlite:///{path}')
    payload = {
        'calories': {'status': 'verified', 'source_ref': 'TKPI-2017-001'},
        'protein': {'status': 'estimated',
                    'estimation_method': 'konversi protein kasar'},
        'fat': {'status': 'unknown'},
        'sodium_mg': {'status': 'not_available'},
        'bdd_percent': {'status': 'reviewed', 'reviewer': 'ahli_gizi',
                        'reviewed_at': '2026-12-18'},
    }
    with engine.begin() as conn:
        conn.exec_driver_sql(
            'CREATE TABLE nutrition_facts ('
            'id INTEGER PRIMARY KEY, ingredient_id INTEGER, '
            'calories NUMERIC(8,1), protein NUMERIC(8,1), '
            'value_status JSON)')
        conn.execute(
            text('INSERT INTO nutrition_facts (id, ingredient_id, calories, '
                 'protein, value_status) VALUES (1, 1, 360, 7, :v)'),
            {'v': json.dumps(payload)})
        conn.exec_driver_sql(
            "INSERT INTO regions (id, name) VALUES (2, 'Kota Madiun')")
        conn.execute(text(
            'INSERT INTO local_availability '
            '(id, ingredient_id, region_id, level, data_status) '
            "VALUES (3, 1, 2, 'unknown', 'unverified')"))
    with engine.connect() as conn:
        nilai = json.loads(conn.execute(text(
            'SELECT value_status FROM nutrition_facts WHERE id=1')).scalar())
        assert conn.execute(text(
            "SELECT count(*) FROM local_availability WHERE level='unknown'"
            )).scalar() == 1
    assert nilai['calories']['source_ref'] == 'TKPI-2017-001'
    assert nilai['protein']['estimation_method'] == 'konversi protein kasar'
    assert nilai['bdd_percent']['reviewer'] == 'ahli_gizi'
    # Validator tidak berubah dan menerima bentuk JSON di atas.
    bersih = ns.validasi_value_status(
        payload, {'calories': 360, 'protein': 7, 'fat': None,
                  'sodium_mg': None, 'bdd_percent': 100})
    assert bersih['sodium_mg']['status'] == 'not_available'


def test_foreign_key_valid_dan_ditegakkan(tmp_path):
    path, _ = _db_lama(tmp_path)
    mp = pytest.MonkeyPatch()
    try:
        assert _run(path, mp, '--apply') == 0
    finally:
        mp.undo()
    engine = create_engine(f'sqlite:///{path}')
    with engine.connect() as conn:
        assert conn.execute(text('PRAGMA foreign_key_check')).fetchall() == []
        fk_lokal = conn.execute(text(
            'PRAGMA foreign_key_list(local_availability)')).fetchall()
        fk_musim = conn.execute(text(
            'PRAGMA foreign_key_list(seasonal_availability)')).fetchall()
        assert len(fk_lokal) == 2
        assert len(fk_musim) == 1

    with engine.begin() as conn:
        conn.exec_driver_sql('PRAGMA foreign_keys=on')
        with pytest.raises(IntegrityError):
            conn.exec_driver_sql(
                "INSERT INTO local_availability "
                "(ingredient_id, region_id, level) VALUES (999, 1, 'unknown')")


def test_unique_constraint_tetap_bekerja(tmp_path):
    path, _ = _db_lama(tmp_path)
    mp = pytest.MonkeyPatch()
    try:
        assert _run(path, mp, '--apply') == 0
    finally:
        mp.undo()
    engine = create_engine(f'sqlite:///{path}')
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO local_availability "
                "(ingredient_id, region_id, level) VALUES (1, 1, 'available')")
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO seasonal_availability "
                "(ingredient_id, month, status) VALUES (1, 1, 'in_season')")


def test_index_tersedia_setelah_migrasi(tmp_path):
    path, _ = _db_lama(tmp_path)
    mp = pytest.MonkeyPatch()
    try:
        assert _run(path, mp, '--apply') == 0
    finally:
        mp.undo()
    engine = create_engine(f'sqlite:///{path}')
    lokal = {i['name'] for i in inspect(engine).get_indexes('local_availability')}
    musim = {i['name'] for i in inspect(engine).get_indexes('seasonal_availability')}
    assert 'ix_local_availability_ingredient_id' in lokal
    assert 'ix_local_availability_region_id' in lokal
    assert 'ix_seasonal_availability_ingredient_id' in musim
    uq_lokal = {u['name'] for u in inspect(engine).get_unique_constraints(
        'local_availability')}
    assert 'uq_local_ingredient_region' in uq_lokal


# --------------------------------------------------------------- B. Migration
def test_migrasi_berjalan_di_salinan_database(tmp_path, monkeypatch):
    path, engine = _db_lama(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    lokal = _kolom(engine, 'local_availability')
    musim = _kolom(engine, 'seasonal_availability')
    assert 'data_status' in lokal
    assert str(lokal['level']['type']).upper() == 'VARCHAR(13)'
    assert {'source', 'data_status'} <= set(musim)


def test_migrasi_tidak_menghilangkan_atau_mengubah_data(tmp_path, monkeypatch):
    path, engine = _db_lama(tmp_path)
    lokal0, musim0 = _baris_lokal(engine), _baris_musim(engine)
    assert _run(path, monkeypatch, '--apply') == 0
    assert _baris_lokal(engine) == lokal0
    assert _baris_musim(engine) == musim0
    with engine.connect() as conn:
        assert conn.execute(text(
            'SELECT count(*) FROM ingredients')).scalar() == 2
        assert conn.execute(text(
            'SELECT count(*) FROM regions')).scalar() == 1


def test_migrasi_idempoten_tanpa_duplikasi(tmp_path, monkeypatch):
    path, engine = _db_lama(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    kolom1 = {t: [c['name'] for c in inspect(engine).get_columns(t)]
              for t in ('local_availability', 'seasonal_availability')}
    assert _run(path, monkeypatch, '--apply') == 0
    kolom2 = {t: [c['name'] for c in inspect(engine).get_columns(t)]
              for t in ('local_availability', 'seasonal_availability')}
    assert kolom1 == kolom2
    assert all(len(v) == len(set(v)) for v in kolom2.values())


def test_rollback_dan_pasang_ulang(tmp_path, monkeypatch):
    path, engine = _db_lama(tmp_path)
    lokal0, musim0 = _baris_lokal(engine), _baris_musim(engine)
    assert _run(path, monkeypatch, '--apply') == 0
    assert _run(path, monkeypatch, '--rollback') == 0

    lokal = _kolom(engine, 'local_availability')
    musim = _kolom(engine, 'seasonal_availability')
    assert 'data_status' not in lokal
    assert str(lokal['level']['type']).upper() == 'VARCHAR(9)'
    assert 'source' not in musim and 'data_status' not in musim
    assert _baris_lokal(engine) == lokal0
    assert _baris_musim(engine) == musim0
    assert {i['name'] for i in inspect(engine).get_indexes(
        'local_availability')} >= {
        'ix_local_availability_ingredient_id',
        'ix_local_availability_region_id'}

    # Rollback kedua aman dan pemasangan ulang berhasil.
    assert _run(path, monkeypatch, '--rollback') == 0
    assert _run(path, monkeypatch, '--apply') == 0
    assert 'data_status' in _kolom(engine, 'local_availability')
    assert _baris_lokal(engine) == lokal0


def test_integrity_dan_foreign_key_setelah_migrasi(tmp_path, monkeypatch):
    path, engine = _db_lama(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    with engine.connect() as conn:
        assert conn.execute(text('PRAGMA integrity_check')).scalar() == 'ok'
        assert conn.execute(text('PRAGMA foreign_key_check')).fetchall() == []


def test_data_lama_tetap_terbaca(tmp_path, monkeypatch):
    path, engine = _db_lama(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    with engine.connect() as conn:
        assert conn.execute(text(
            "SELECT source FROM local_availability WHERE id=1")).scalar() == \
            'survei_lapangan'
        assert conn.execute(text(
            "SELECT status FROM seasonal_availability WHERE id=3")).scalar() == \
            'off_season'
        assert conn.execute(text(
            'SELECT data_status FROM local_availability WHERE id=1')).scalar() \
            is None


# ---------------------------------------------------- C. Integritas data lama
DDL_INTI = """
CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE regions (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE nutrition_facts (
  id INTEGER PRIMARY KEY, ingredient_id INTEGER, calories NUMERIC(8,1),
  value_status JSON, source VARCHAR(100));
CREATE TABLE nutrition_variants (
  id INTEGER PRIMARY KEY, ingredient_id INTEGER, variant_key VARCHAR(32),
  value_status JSON);
CREATE TABLE recipes (id INTEGER PRIMARY KEY, name VARCHAR(100), servings INTEGER);
CREATE TABLE recipe_ingredients (
  id INTEGER PRIMARY KEY, recipe_id INTEGER, ingredient_id INTEGER,
  quantity NUMERIC(10,3));
CREATE TABLE prices (id INTEGER PRIMARY KEY, ingredient_id INTEGER,
  price NUMERIC(12,2));
CREATE TABLE ingredient_allergens (
  id INTEGER PRIMARY KEY, ingredient_id INTEGER, token VARCHAR(40));
CREATE TABLE local_production_records (
  id INTEGER PRIMARY KEY, commodity_name VARCHAR(120), dedupe_key VARCHAR(32));
CREATE TABLE local_production_history (
  id INTEGER PRIMARY KEY, record_id INTEGER, dedupe_key VARCHAR(32));
CREATE TABLE local_availability (
  id INTEGER PRIMARY KEY, ingredient_id INTEGER, region_id INTEGER,
  level VARCHAR(9), source VARCHAR(150));
CREATE TABLE seasonal_availability (
  id INTEGER PRIMARY KEY, ingredient_id INTEGER, month INTEGER,
  status VARCHAR(10));
INSERT INTO ingredients VALUES (1, 'Beras');
INSERT INTO regions VALUES (1, 'Madiun');
INSERT INTO nutrition_facts VALUES (1, 1, 360, NULL, 'TKPI');
INSERT INTO nutrition_variants VALUES (1, 1, 'raw', NULL);
INSERT INTO recipes VALUES (1, 'Nasi', 4);
INSERT INTO recipe_ingredients VALUES (1, 1, 1, 150);
INSERT INTO prices VALUES (1, 1, 13000);
INSERT INTO ingredient_allergens VALUES (1, 1, 'gandum');
INSERT INTO local_production_records VALUES (1, 'Padi', 'k1');
INSERT INTO local_production_history VALUES (1, 1, 'k1');
INSERT INTO local_availability VALUES (1, 1, 1, 'available', 'survei');
INSERT INTO seasonal_availability VALUES (1, 1, 1, 'in_season');
"""


def test_jumlah_dan_nilai_data_inti_tidak_berubah(tmp_path, monkeypatch):
    path = tmp_path / 'inti.db'
    engine = create_engine(f'sqlite:///{path}')
    with engine.begin() as conn:
        for stmt in DDL_INTI.strip().split(';'):
            if stmt.strip():
                conn.exec_driver_sql(stmt)

    def snapshot():
        hasil = {}
        with engine.connect() as conn:
            for t in ('ingredients', 'nutrition_facts', 'nutrition_variants',
                      'recipes', 'recipe_ingredients', 'prices',
                      'ingredient_allergens', 'local_production_records',
                      'local_production_history', 'local_availability',
                      'seasonal_availability'):
                rows = conn.execute(text(
                    f'SELECT * FROM "{t}" ORDER BY id')).fetchall()
                hasil[t] = [tuple(r) for r in rows]
        return hasil

    sebelum = snapshot()
    assert _run(path, monkeypatch, '--apply') == 0
    sesudah = snapshot()
    # Kolom baru ditambahkan di akhir; kolom lama harus sama persis.
    for t, rows0 in sebelum.items():
        rows1 = [r[:len(rows0[0])] for r in sesudah[t]]
        assert rows1 == rows0, f'{t} berubah'
        assert len(sesudah[t]) == len(rows0)
    with engine.connect() as conn:
        assert conn.execute(text(
            'SELECT calories FROM nutrition_facts')).scalar() == 360
        assert conn.execute(text(
            'SELECT price FROM prices')).scalar() == 13000
        assert conn.execute(text(
            'SELECT quantity FROM recipe_ingredients')).scalar() == 150
        assert conn.execute(text(
            'SELECT servings FROM recipes')).scalar() == 4


# ------------------------------------------------------- D. Kompatibilitas app
def test_impor_modul_aplikasi_tetap_berjalan():
    import app.models.catalog  # noqa: F401
    import app.models.price  # noqa: F401
    import app.models.recipe  # noqa: F401
    import app.schemas.master  # noqa: F401

    assert tuple(s.value for s in enums.DataStatus) == ns.STATUS


def test_kontrak_validator_tidak_berubah():
    assert ns.STATUS == (
        'verified', 'reviewed', 'estimated', 'unverified', 'unknown',
        'not_available')
    assert 'bdd_percent' in ns.NUTRIEN
    assert ns.status_efektif('sodium_mg', {'sodium_mg': None}, None, 'verified') \
        == 'unknown'
    assert ns.status_efektif('protein', {'protein': 0}, None, None) == 'unverified'
