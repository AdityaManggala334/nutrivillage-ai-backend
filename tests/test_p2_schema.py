"""Uji migrasi skema Tahap 2 (kolom Dataset V2).

Memastikan: kolom baru terbentuk, baris lama tidak berubah, tabel alergen
terbentuk, dan menjalankan ulang tidak menggandakan apa pun.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    'mig2', ROOT / 'scripts' / 'migrate_p2_dataset_v2_schema.py')
mig2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig2)

DDL = """
CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE recipes (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE nutrition_facts (id INTEGER PRIMARY KEY, ingredient_id INTEGER, calories NUMERIC(8,1));
CREATE TABLE recipe_ingredients (id INTEGER PRIMARY KEY, recipe_id INTEGER, ingredient_id INTEGER, quantity NUMERIC(10,3));
CREATE TABLE prices (id INTEGER PRIMARY KEY, price NUMERIC(12,2));
INSERT INTO ingredients (id,name) VALUES (1,'Beras');
INSERT INTO recipes (id,name) VALUES (1,'Nasi');
INSERT INTO nutrition_facts (id,ingredient_id,calories) VALUES (1,1,360);
INSERT INTO recipe_ingredients (id,recipe_id,ingredient_id,quantity) VALUES (1,1,1,150);
INSERT INTO prices (id,price) VALUES (1,13000);
"""


def _jalankan(path, monkeypatch):
    monkeypatch.setattr(sys, 'argv',
                        ['mig2', '--apply', '--url', f'sqlite:///{path}'])
    return mig2.main()


def test_migrasi_tahap2(tmp_path, monkeypatch):
    path = tmp_path / 'v2.db'
    engine = create_engine(f'sqlite:///{path}')
    with engine.begin() as conn:
        for stmt in DDL.strip().split(';'):
            if stmt.strip():
                conn.exec_driver_sql(stmt)

    assert _jalankan(path, monkeypatch) == 0

    di = inspect(engine)
    kolom = {t: {c['name'] for c in di.get_columns(t)} for t in mig2.KOLOM}
    for t, wajib in mig2.KOLOM.items():
        assert set(wajib) <= kolom[t], f'{t} kurang {set(wajib) - kolom[t]}'
    assert 'ingredient_allergens' in di.get_table_names()

    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM recipes')).scalar() == 1
        assert conn.execute(text('SELECT count(*) FROM nutrition_facts')).scalar() == 1
        assert conn.execute(text('SELECT calories FROM nutrition_facts')).scalar() == 360
        assert conn.execute(text('SELECT price FROM prices')).scalar() == 13000

    # jalankan dua kali: tidak boleh gagal dan tidak menggandakan
    assert _jalankan(path, monkeypatch) == 0
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM recipes')).scalar() == 1


def test_kolom_baru_boleh_null(tmp_path, monkeypatch):
    path = tmp_path / 'v2b.db'
    engine = create_engine(f'sqlite:///{path}')
    with engine.begin() as conn:
        for stmt in DDL.strip().split(';'):
            if stmt.strip():
                conn.exec_driver_sql(stmt)
    assert _jalankan(path, monkeypatch) == 0

    with engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE prices SET price_basis=NULL, package_size=NULL, data_status=NULL WHERE id=1")
        conn.exec_driver_sql(
            "INSERT INTO ingredient_allergens (ingredient_id, token, status) "
            "VALUES (1, 'gandum', 'belum_diketahui')")
    with engine.connect() as conn:
        assert conn.execute(text('SELECT price_basis FROM prices')).scalar() is None
        assert conn.execute(
            text("SELECT status FROM ingredient_allergens")).scalar() == 'belum_diketahui'
