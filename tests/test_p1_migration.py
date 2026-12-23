"""Uji migrasi nullable gizi (tahap P1-1).

Membangun tabel gaya lama (NOT NULL) lalu memastikan migrasi membuat kolom
nullable tanpa kehilangan baris.
"""
from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.models.catalog import NutritionFact  # noqa: E402
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    'mig', ROOT / 'scripts' / 'migrate_p1_nullable_nutrition.py')
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

DDL = """
CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL);
CREATE TABLE nutrition_facts (
  id INTEGER PRIMARY KEY,
  ingredient_id INTEGER NOT NULL REFERENCES ingredients(id),
  calories NUMERIC(8,1) NOT NULL DEFAULT '0',
  protein NUMERIC(8,1) NOT NULL DEFAULT '0',
  carbs NUMERIC(8,1) NOT NULL DEFAULT '0',
  fat NUMERIC(8,1) NOT NULL DEFAULT '0',
  fiber NUMERIC(8,1) NOT NULL DEFAULT '0',
  bdd_percent NUMERIC(5,1) NOT NULL DEFAULT '100',
  calcium_mg NUMERIC(8,1) NOT NULL DEFAULT '0',
  iron_mg NUMERIC(8,1) NOT NULL DEFAULT '0',
  vitamin_a_mcg NUMERIC(8,1) NOT NULL DEFAULT '0',
  vitamin_c_mg NUMERIC(8,1) NOT NULL DEFAULT '0',
  sugar_g NUMERIC(8,1) NOT NULL DEFAULT '0',
  sodium_mg NUMERIC(8,1) NOT NULL DEFAULT '0',
  details JSON NOT NULL,
  source VARCHAR(100) NOT NULL DEFAULT 'TKPI Kemenkes RI'
);
INSERT INTO ingredients (id, name) VALUES (1, 'Beras');
INSERT INTO nutrition_facts
  (id, ingredient_id, calories, protein, carbs, fat, fiber, bdd_percent,
   calcium_mg, iron_mg, vitamin_a_mcg, vitamin_c_mg, sugar_g, sodium_mg,
   details, source)
  VALUES (1, 1, 360, 7, 80, 1, 1, 100, 10, 1, 0, 0, 0, 5, '{}', 'TKPI');
"""


def test_migrasi_membuat_kolom_nullable(tmp_path):
    path = tmp_path / 'lama.db'
    engine = create_engine(f'sqlite:///{path}')
    with engine.begin() as conn:
        for stmt in DDL.strip().split(';'):
            if stmt.strip():
                conn.exec_driver_sql(stmt)

    assert mig._masih_notnull(engine, 'nutrition_facts'), 'prasyarat: masih NOT NULL'

    mig._migrasi_sqlite(engine, 'nutrition_facts', NutritionFact, path)

    kolom = {c['name']: c['nullable'] for c in inspect(engine).get_columns('nutrition_facts')}
    for nama in ('calories', 'protein', 'sodium_mg', 'sugar_g'):
        assert kolom[nama] is True, f'{nama} harus nullable'

    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM nutrition_facts')).scalar() == 1
        assert conn.execute(text('SELECT calories FROM nutrition_facts')).scalar() == 360

    # NULL benar-benar bisa disimpan
    with engine.begin() as conn:
        conn.execute(text('UPDATE nutrition_facts SET calories = NULL WHERE id = 1'))
    with engine.connect() as conn:
        assert conn.execute(text('SELECT calories FROM nutrition_facts')).scalar() is None
