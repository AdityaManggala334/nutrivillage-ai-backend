"""Migration Tahap 2: kolom untuk menyimpan makna Dataset V2.

Semua kolom baru nullable dan tanpa default: NULL berarti "belum diisi", bukan
nol, dan penambahan kolom tidak mengubah baris lama.

    python scripts/migrate_p2_dataset_v2_schema.py            # pratinjau
    python scripts/migrate_p2_dataset_v2_schema.py --apply    # jalankan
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
from app.models.catalog import IngredientAllergen  # noqa: E402

#: tabel -> {kolom: tipe}. Dipakai SQLite dan MySQL (keduanya menerima bentuk ini).
KOLOM: dict[str, dict[str, str]] = {
    'recipes': {
        'net_weight_g': 'DECIMAL(10,2)',
        'cooked_weight_g': 'DECIMAL(10,2)',
        'portion_weight_g': 'DECIMAL(10,2)',
        'cooking_method': 'VARCHAR(100)',
        'data_status': 'VARCHAR(24)',
        'source_recipe': 'VARCHAR(200)',
    },
    'ingredients': {
        'condition': 'VARCHAR(24)',
        'identity_status': 'VARCHAR(24)',
        'density_g_per_ml': 'DECIMAL(6,3)',
        'data_status': 'VARCHAR(24)',
        'source_data': 'VARCHAR(200)',
    },
    'nutrition_facts': {
        'basis': 'VARCHAR(60)',
        'condition': 'VARCHAR(24)',
        'data_status': 'VARCHAR(24)',
        'estimation_method': 'VARCHAR(200)',
    },
    'recipe_ingredients': {
        'weight_gross_g': 'DECIMAL(10,2)',
        'weight_net_g': 'DECIMAL(10,2)',
        'original_unit': 'VARCHAR(20)',
        'cooking_method': 'VARCHAR(100)',
        'data_status': 'VARCHAR(24)',
    },
    'prices': {
        'package_size': 'DECIMAL(10,3)',
        'package_unit': 'VARCHAR(20)',
        'price_basis': 'VARCHAR(16)',
        'data_status': 'VARCHAR(24)',
    },
}


def _sqlite_path(url: str) -> Path | None:
    if not url.startswith('sqlite'):
        return None
    return Path(url.split('///', 1)[-1])


def _kolom_ada(engine, tabel: str) -> set[str]:
    return {c['name'] for c in inspect(engine).get_columns(tabel)}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--apply', action='store_true')
    p.add_argument('--url', default=None, help='override DATABASE_URL (uji)')
    a = p.parse_args()

    url = a.url or settings.database_url
    print(f'Target: {url}')
    engine = create_engine(url)
    di = inspect(engine)

    tabel_missing = [t for t in KOLOM if t not in di.get_table_names()]
    if tabel_missing:
        print(f'GAGAL: tabel tidak ditemukan: {tabel_missing}')
        return 2

    rencana = {t: [k for k in kol if k not in _kolom_ada(engine, t)]
               for t, kol in KOLOM.items()}
    total = sum(len(v) for v in rencana.values())
    baru_tabel = 'ingredient_allergens' not in di.get_table_names()

    for t, kol in rencana.items():
        if kol:
            print(f'  {t}: +{len(kol)} kolom ({", ".join(kol)})')
    if baru_tabel:
        print('  +tabel ingredient_allergens')

    if not total and not baru_tabel:
        print('Skema sudah mutakhir.')
        return 0
    if not a:
        print('\nPratinjau saja. Jalankan dengan --apply untuk menulis.')
        return 0

    path = _sqlite_path(url)
    if path:
        if not path.exists():
            print(f'GAGAL: database tidak ada di {path}')
            return 2
        cadangan = path.with_suffix(f'.bak-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}')
        shutil.copy2(path, cadangan)
        print(f'Backup: {cadangan}')

    sebelum = {}
    with engine.connect() as conn:
        from sqlalchemy import text
        for t in list(KOLOM) + (['ingredient_allergens'] if baru_tabel else []):
            if t in di.get_table_names():
                sebelum[t] = conn.execute(text(f'SELECT count(*) FROM {t}')).scalar()

    with engine.begin() as conn:
        for t, kol in rencana.items():
            for k in kol:
                conn.exec_driver_sql(f'ALTER TABLE {t} ADD COLUMN {k} {KOLOM[t][k]}')

    if baru_tabel:
        with engine.begin() as conn:
            conn.exec_driver_sql(str(CreateTable(IngredientAllergen.__table__).compile(engine)))
            for ix in IngredientAllergen.__table__.indexes:
                conn.exec_driver_sql(str(CreateIndex(ix).compile(engine)))

    # Verifikasi: kolom ada, jumlah baris tidak berubah.
    gagal = []
    for t, kol in KOLOM.items():
        ada = _kolom_ada(engine, t)
        hilang = [k for k in kol if k not in ada]
        if hilang:
            gagal.append(f'{t}: kolom tidak terbentuk {hilang}')
    if baru_tabel and 'ingredient_allergens' not in inspect(engine).get_table_names():
        gagal.append('tabel ingredient_allergens tidak terbentuk')

    from sqlalchemy import text
    with engine.connect() as conn:
        for t, n in sebelum.items():
            kini = conn.execute(text(f'SELECT count(*) FROM {t}')).scalar()
            if kini != n:
                gagal.append(f'{t}: baris {n} -> {kini}')

    if gagal:
        for g in gagal:
            print(f'GAGAL: {g}')
        return 3
    print(f'OK: {total} kolom ditambahkan, {len(sebelum)} tabel tidak berubah jumlah barisnya.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
