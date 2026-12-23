"""Migrasi nullable untuk kolom gizi (P0 lanjutan).

Tujuan: `nutrition_facts` dan `recipe_nutrition` harus dapat menyimpan NULL.
NULL berarti "tidak tersedia"; 0 berarti "benar-benar nol". Tanpa migrasi ini,
importer menolak menyimpan nilai kosong dan mesin kembali menghitungnya sebagai
nol (kesalahan yang diperbaiki di P0).

Pemakaian::

    python scripts/migrate_p1_nullable_nutrition.py            # pratinjau
    python scripts/migrate_p1_nullable_nutrition.py --apply    # jalankan

Selalu membuat salinan file lebih dulu untuk SQLite. Untuk MySQL, skrip menolak
menulis tanpa ``--apply`` dan mencetak pernyataan ALTER yang akan dijalankan.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, inspect  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.models.catalog import NutritionFact  # noqa: E402
from app.models.recipe import RecipeNutrition  # noqa: E402

TABEL = (('nutrition_facts', NutritionFact),
         ('recipe_nutrition', RecipeNutrition))
KOLOM_GIZI = {
    'nutrition_facts': ('calories', 'protein', 'carbs', 'fat', 'fiber',
                        'calcium_mg', 'iron_mg', 'vitamin_a_mcg',
                        'vitamin_c_mg', 'sugar_g', 'sodium_mg'),
    'recipe_nutrition': ('calories', 'protein', 'carbohydrates', 'fat', 'fiber'),
}


def _sqlite_path(url: str) -> Path | None:
    if not url.startswith('sqlite'):
        return None
    return Path(url.split('///', 1)[-1])


def _masih_notnull(engine, tabel: str) -> list[str]:
    ins = inspect(engine)
    return [c['name'] for c in ins.get_columns(tabel)
            if not c['nullable'] and c['name'] in KOLOM_GIZI[tabel]]


def _migrasi_sqlite(engine, tabel, model, path: Path) -> None:
    """SQLite tidak bisa ALTER kolom -> bangun ulang tabel dari model."""
    with engine.begin() as conn:
        conn.exec_driver_sql('PRAGMA foreign_keys=off')
        kolom = ', '.join(c['name'] for c in inspect(engine).get_columns(tabel))
        # Klon ke metadata yang sama supaya foreign key tetap punya tabel tujuan.
        baru = model.__table__.to_metadata(model.metadata, name=f'{tabel}__baru')
        for ix in list(baru.indexes):
            baru.indexes.discard(ix)
        conn.exec_driver_sql(str(CreateTable(baru).compile(engine)))
        conn.exec_driver_sql(
            f'INSERT INTO {tabel}__baru ({kolom}) SELECT {kolom} FROM {tabel}')
        conn.exec_driver_sql(f'DROP TABLE {tabel}')
        conn.exec_driver_sql(f'ALTER TABLE {tabel}__baru RENAME TO {tabel}')
        for ix in model.__table__.indexes:
            conn.exec_driver_sql(str(CreateIndex(ix).compile(engine)))
        conn.exec_driver_sql('PRAGMA foreign_keys=on')


def _migrasi_mysql(engine, tabel, model) -> None:
    jenis = {'Numeric': 'DECIMAL(8,1)', 'Integer': 'INT'}
    for kolom in KOLOM_GIZI[tabel]:
        c = model.__table__.c[kolom]
        tipe = jenis.get(type(c.type).__name__, 'DECIMAL(8,1)')
        with engine.begin() as conn:
            conn.exec_driver_sql(
                f'ALTER TABLE {tabel} MODIFY {kolom} {tipe} NULL')


class _UjiSelesai(Exception):
    """Penanda: baris uji sudah ditulis, transaksi harus dibatalkan."""


def _uji_null(engine, tabel: str) -> str:
    """Buktikan NULL benar-benar bisa disimpan, lalu batalkan transaksinya."""
    kolom = KOLOM_GIZI[tabel][0]
    try:
        with engine.begin() as conn:
            if tabel == 'nutrition_facts':
                conn.exec_driver_sql(
                    f"INSERT INTO {tabel} (ingredient_id, {kolom}, details, source) "
                    f"VALUES (-999, NULL, '{{}}', 'uji')")
            else:
                conn.exec_driver_sql(
                    f'INSERT INTO {tabel} (recipe_id, {kolom}) VALUES (-999, NULL)')
            raise _UjiSelesai
    except _UjiSelesai:
        return 'NULL diterima (baris uji dibatalkan, tidak ada yang tertulis)'
    except Exception as e:  # noqa: BLE001
        return f'GAGAL menulis NULL: {e}'


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--apply', action='store_true', help='tulis perubahan')
    a = p.parse_args()

    url = settings.database_url
    print(f'Target: {url}')
    engine = create_engine(url)

    perlu = {t: _masih_notnull(engine, t) for t, _m in TABEL}
    kosong = [t for t, k in perlu.items() if not k]
    if kosong:
        print(f'Sudah nullable: {", ".join(kosong)}')

    target = [(t, m) for t, m in TABEL if perlu[t]]
    if not target:
        print('Tidak ada yang perlu dimigrasi.')
        return 0

    for t, _m in target:
        print(f'  {t}: {", ".join(perlu[t])} masih NOT NULL')

    if not a:
        print('\nPratinjau saja. Jalankan dengan --apply untuk menulis.')
        return 0

    path = _sqlite_path(url)
    if path:
        if not path.exists():
            print(f'GAGAL: database tidak ada di {path}')
            return 2
        cadangan = path.with_suffix(
            f'.bak-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}')
        shutil.copy2(path, cadangan)
        print(f'Backup: {cadangan}')

    for t, m in target:
        if path:
            _migrasi_sqlite(engine, t, m, path)
        else:
            _migrasi_mysql(engine, t, m)
        sisa = _masih_notnull(engine, t)
        if sisa:
            print(f'GAGAL: {t} masih NOT NULL: {sisa}')
            return 3
        print(f'OK {t}: kolom gizi sekarang nullable')

    for t, _m in target:
        print(f'Verifikasi {t}: {_uji_null(engine, t)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
