"""Uji migrasi Tahap 3: kolom, tabel, indeks, idempotensi, rollback.

Berjalan pada database SQLite sementara — tidak menyentuh database aplikasi.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    'mig3', ROOT / 'scripts' / 'migrate_p3_review_schema.py')
mig3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig3)

DDL = """
CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE regions (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(100));
CREATE TABLE nutrition_facts (
  id INTEGER PRIMARY KEY,
  ingredient_id INTEGER NOT NULL,
  calories NUMERIC(8,1),
  source VARCHAR(100) NOT NULL DEFAULT 'TKPI'
);
INSERT INTO ingredients (id,name) VALUES (1,'Beras');
INSERT INTO regions (id,name) VALUES (1,'Kabupaten Madiun');
INSERT INTO users (id,email) VALUES (1,'admin@contoh.id');
INSERT INTO nutrition_facts (id,ingredient_id,calories) VALUES (1,1,360);
"""


def _db(tmp_path, nama='p3.db'):
    path = tmp_path / nama
    engine = create_engine(f'sqlite:///{path}')
    with engine.begin() as conn:
        for stmt in DDL.strip().split(';'):
            if stmt.strip():
                conn.exec_driver_sql(stmt)
    return path, engine


def _run(path, monkeypatch, *arg):
    monkeypatch.setattr(sys, 'argv',
                        ['mig3', '--url', f'sqlite:///{path}', *arg])
    return mig3.main()


def test_apply_menambah_skema_tanpa_mengubah_data(tmp_path, monkeypatch):
    path, engine = _db(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0

    di = inspect(engine)
    kolom = {c['name'] for c in di.get_columns('nutrition_facts')}
    assert 'value_status' in kolom
    for t in ('nutrition_variants', 'local_production_records',
              'local_production_history'):
        assert t in di.get_table_names()

    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM nutrition_facts')).scalar() == 1
        assert conn.execute(text('SELECT calories FROM nutrition_facts')).scalar() == 360
        assert conn.execute(text('SELECT value_status FROM nutrition_facts')).scalar() is None


def test_idempoten(tmp_path, monkeypatch):
    path, _ = _db(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    assert _run(path, monkeypatch, '--apply') == 0


def test_rollback_menghapus_objek_tahap3(tmp_path, monkeypatch):
    path, engine = _db(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    assert _run(path, monkeypatch, '--rollback') == 0

    di = inspect(engine)
    for t in ('nutrition_variants', 'local_production_records',
              'local_production_history'):
        assert t not in di.get_table_names()
    assert 'value_status' not in {c['name'] for c in di.get_columns('nutrition_facts')}

    # data lama selamat
    with engine.connect() as conn:
        assert conn.execute(text('SELECT calories FROM nutrition_facts')).scalar() == 360
    # bisa dipasang ulang setelah rollback
    assert _run(path, monkeypatch, '--apply') == 0


def test_unique_identitas_varian(tmp_path, monkeypatch):
    path, engine = _db(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    sql = ("INSERT INTO nutrition_variants "
           "(ingredient_id, variant_key, data_status, identity_key) "
           "VALUES (1, 'raw', 'unverified', :k)")
    with engine.begin() as conn:
        conn.execute(text(sql), {'k': 'abc'})
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text(sql), {'k': 'abc'})
    # kunci berbeda -> boleh
    with engine.begin() as conn:
        conn.execute(text(sql), {'k': 'def'})


def test_unique_dedupe_produksi(tmp_path, monkeypatch):
    path, engine = _db(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    sql = ("INSERT INTO local_production_records "
           "(commodity_name, mapping_status, period_year, data_kind, dedupe_key) "
           "VALUES ('Alpukat', 'unmapped', 2025, 'annual_production', :k)")
    with engine.begin() as conn:
        conn.execute(text(sql), {'k': 'k1'})
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text(sql), {'k': 'k1'})


def test_json_dan_null_kompatibel_sqlite(tmp_path, monkeypatch):
    path, engine = _db(tmp_path)
    assert _run(path, monkeypatch, '--apply') == 0
    payload = {'sodium_mg': {'status': 'not_available', 'source': None,
                             'method': None}}
    with engine.begin() as conn:
        conn.execute(
            text('UPDATE nutrition_facts SET value_status = :v'),
            {'v': json.dumps(payload)})
        conn.execute(
            text("INSERT INTO nutrition_variants (ingredient_id, variant_key, "
                 "data_status, identity_key, calories, value_status) "
                 "VALUES (1, 'boiled', 'estimated', 'v1', NULL, :v)"),
            {'v': json.dumps(payload)})
    with engine.connect() as conn:
        v = conn.execute(text('SELECT value_status FROM nutrition_facts')).scalar()
        assert json.loads(v)['sodium_mg']['status'] == 'not_available'
        n = conn.execute(
            text('SELECT calories FROM nutrition_variants')).scalar()
        assert n is None, 'NULL harus tetap NULL, bukan 0'
