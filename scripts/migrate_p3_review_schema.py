"""Migrasi Tahap 3: varian gizi, status per nilai, dan data produksi.

Menambah (tidak mengubah) skema:
* ``nutrition_facts.value_status``    — status per nilai (JSON, nullable)
* ``nutrition_variants``              — gizi untuk kondisi lain
* ``local_production_records``        — produksi tahunan/bulanan
* ``local_production_history``        — jejak koreksi (append-only)

Pemakaian::

    python scripts/migrate_p3_review_schema.py              # pratinjau
    python scripts/migrate_p3_review_schema.py --apply      # tulis + backup
    python scripts/migrate_p3_review_schema.py --rollback   # buang objek Tahap 3

Tidak menyentuh baris lama dan tidak mengubah kolom yang sudah ada.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.models.catalog import (  # noqa: E402
    LocalProductionHistory, LocalProductionRecord, NutritionVariant,
)

KOLOM_BARU = ('value_status',)
TABEL_BARU = (NutritionVariant, LocalProductionRecord, LocalProductionHistory)
#: urutan drop dibalik supaya foreign key tidak menghalangi.
URUTAN_DROP = ('local_production_history', 'local_production_records',
               'nutrition_variants')


def _path_sqlite(url: str) -> Path | None:
    return Path(url.split('///', 1)[-1]) if url.startswith('sqlite') else None


def _tabel(engine) -> list[str]:
    return inspect(engine).get_table_names()


def _q(engine, nama: str) -> str:
    """Kutip nama tabel sesuai dialek: backtick untuk MySQL, kutip ganda SQLite."""
    return f'`{nama}`' if engine.dialect.name != 'sqlite' else f'"{nama}"'


def _hitung(engine, tabel: list[str]) -> dict[str, int]:
    hasil = {}
    with engine.connect() as conn:
        for t in tabel:
            hasil[t] = conn.execute(
                text(f'SELECT count(*) FROM {_q(engine, t)}')).scalar()
    return hasil


def _buat_tabel(engine, model) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(str(CreateTable(model.__table__).compile(engine)))
        for ix in model.__table__.indexes:
            conn.exec_driver_sql(str(CreateIndex(ix).compile(engine)))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--apply', action='store_true')
    p.add_argument('--rollback', action='store_true')
    p.add_argument('--url', default=None, help='override DATABASE_URL (uji)')
    a = p.parse_args()

    url = a.url or settings.database_url
    print(f'Target: {url}')
    engine = create_engine(url)
    ada = _tabel(engine)

    if 'nutrition_facts' not in ada:
        print('GAGAL: tabel nutrition_facts tidak ada. Database salah?')
        return 2

    if a.rollback:
        return _rollback(engine, url)

    kolom = {c['name'] for c in inspect(engine).get_columns('nutrition_facts')}
    perlu_kolom = [k for k in KOLOM_BARU if k not in kolom]
    perlu_tabel = [m for m in TABEL_BARU if m.__tablename__ not in ada]

    if not perlu_kolom and not perlu_tabel:
        print('Skema sudah mutakhir.')
        return 0
    for k in perlu_kolom:
        print(f'  nutrition_facts: +kolom {k}')
    for m in perlu_tabel:
        print(f'  +tabel {m.__tablename__}')

    if not a.apply:
        print('\nPratinjau saja. Jalankan dengan --apply untuk menulis.')
        return 0

    lama = [t for t in ada if t not in URUTAN_DROP]
    sebelum = _hitung(engine, lama)

    path = _path_sqlite(url)
    if path:
        if not path.exists():
            print(f'GAGAL: database tidak ada di {path}')
            return 2
        cadangan = path.with_suffix(f'.bak-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}')
        shutil.copy2(path, cadangan)
        print(f'Backup: {cadangan}')

    for k in perlu_kolom:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                f'ALTER TABLE nutrition_facts ADD COLUMN {k} JSON')
    for m in perlu_tabel:
        _buat_tabel(engine, m)

    # Verifikasi: objek terbentuk, baris lama tidak berubah.
    gagal = []
    kolom2 = {c['name'] for c in inspect(engine).get_columns('nutrition_facts')}
    if any(k not in kolom2 for k in KOLOM_BARU):
        gagal.append('kolom value_status tidak terbentuk')
    ada2 = _tabel(engine)
    for m in TABEL_BARU:
        if m.__tablename__ not in ada2:
            gagal.append(f"tabel {m.__tablename__} tidak terbentuk")
    sesudah = _hitung(engine, lama)
    for t, n in sebelum.items():
        if sesudah[t] != n:
            gagal.append(f'{t}: baris {n} -> {sesudah[t]}')
    if url.startswith('sqlite'):
        with engine.connect() as conn:
            if conn.execute(text('PRAGMA integrity_check')).scalar() != 'ok':
                gagal.append('integrity_check gagal')

    if gagal:
        for g in gagal:
            print(f'GAGAL: {g}')
        return 3
    print(f'OK: {len(perlu_kolom)} kolom + {len(perlu_tabel)} tabel; '
          f'{len(sebelum)} tabel lama tidak berubah jumlah barisnya.')
    return 0


def _rollback(engine, url: str) -> int:
    ada = _tabel(engine)
    dibuang = []
    with engine.begin() as conn:
        if url.startswith('sqlite'):
            conn.exec_driver_sql('PRAGMA foreign_keys=off')
        for t in URUTAN_DROP:
            if t in ada:
                conn.exec_driver_sql(f'DROP TABLE "{t}"')
                dibuang.append(t)
        kolom = {c['name'] for c in inspect(engine).get_columns('nutrition_facts')}
        if 'value_status' in kolom:
            conn.exec_driver_sql(
                'ALTER TABLE nutrition_facts DROP COLUMN value_status')
            dibuang.append('nutrition_facts.value_status')
        if url.startswith('sqlite'):
            conn.exec_driver_sql('PRAGMA foreign_keys=on')

    if not dibuang:
        print('Tidak ada objek Tahap 3 yang perlu dibuang.')
        return 0
    print('Rollback OK: ' + ', '.join(dibuang))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
