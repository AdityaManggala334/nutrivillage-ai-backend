"""Migrasi Tahap 4 (Stage 5B.2A.2.3): kualitas data ketersediaan.

Menambah (tidak mengubah baris lama):
* ``local_availability.data_status``    VARCHAR(24)  NULL
* ``local_availability.level``          VARCHAR(13)  (muat not_available/unknown)
* ``seasonal_availability.source``      VARCHAR(150) NULL
* ``seasonal_availability.data_status`` VARCHAR(24)  NULL

Status musim ``unknown`` masuk kosakata enum; ``status`` tetap VARCHAR(10).
Semua kolom baru nullable tanpa default: baris lama tidak diklaim berkualitas
apa pun.

Pemakaian::

    python scripts/migrate_p4_data_quality_schema.py              # pratinjau
    python scripts/migrate_p4_data_quality_schema.py --apply      # tulis + backup
    python scripts/migrate_p4_data_quality_schema.py --rollback   # buang objek Tahap 4

Hanya SQLite yang dapat diterapkan otomatis (backup file + uji rollback).
MySQL/TiDB: pratinjau mencetak ALTER yang diperlukan; penerapan manual setelah
backup dan uji terpisah (belum diuji di tahap ini).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, inspect, text  # noqa: E402

from app.core.config import settings  # noqa: E402

KOLOM_BARU: dict[str, dict[str, str]] = {
    'local_availability': {'data_status': 'VARCHAR(24)'},
    'seasonal_availability': {
        'source': 'VARCHAR(150)',
        'data_status': 'VARCHAR(24)',
    },
}
ENUM_LOKAL = ('abundant', 'available', 'limited', 'not_available', 'unknown')
ENUM_MUSIM = ('in_season', 'shoulder', 'off_season', 'unknown')
ENUM_LOKAL_LAMA = ('abundant', 'available', 'limited')
ENUM_MUSIM_LAMA = ('in_season', 'shoulder', 'off_season')
LEBAR_LOKAL_BARU = 13
LEBAR_LOKAL_LAMA = 9


def _path_sqlite(url: str) -> Path | None:
    return Path(url.split('///', 1)[-1]) if url.startswith('sqlite') else None


def _tabel(engine) -> list[str]:
    return inspect(engine).get_table_names()


def _hitung(engine, tabel: list[str]) -> dict[str, int]:
    hasil = {}
    with engine.connect() as conn:
        for t in tabel:
            hasil[t] = conn.execute(
                text(f'SELECT count(*) FROM "{t}"')).scalar()
    return hasil


def _digest(engine, tabel: str, kolom: list[str]) -> str:
    daftar = ', '.join(f'"{k}"' for k in kolom)
    with engine.connect() as conn:
        baris = conn.execute(text(
            f'SELECT {daftar} FROM "{tabel}" ORDER BY id')).fetchall()
    return hashlib.sha256(json.dumps(
        [list(r) for r in baris], default=str).encode()).hexdigest()[:32]


def _tipe(engine, tabel: str, kolom: str) -> str:
    for c in inspect(engine).get_columns(tabel):
        if c['name'] == kolom:
            return str(c['type']).upper()
    return ''


def _ddl_lokal_sqlite(nama: str, lebar: int, dengan_status: bool) -> str:
    kolom = [
        'id INTEGER NOT NULL',
        'ingredient_id INTEGER NOT NULL',
        'region_id INTEGER NOT NULL',
        f"level VARCHAR({lebar}) DEFAULT 'available' NOT NULL",
        'source VARCHAR(150)',
    ]
    if dengan_status:
        kolom.append('data_status VARCHAR(24)')
    kolom += [
        'PRIMARY KEY (id)',
        'CONSTRAINT uq_local_ingredient_region UNIQUE (ingredient_id, region_id)',
        'FOREIGN KEY(ingredient_id) REFERENCES ingredients (id) ON DELETE CASCADE',
        'FOREIGN KEY(region_id) REFERENCES regions (id) ON DELETE CASCADE',
    ]
    return f'CREATE TABLE "{nama}" (\n\t' + ', \n\t'.join(kolom) + '\n)'


def _rebuild_lokal_sqlite(engine, *, lebar: int, dengan_status: bool) -> None:
    daftar = ', '.join(
        f'"{k}"' for k in ('id', 'ingredient_id', 'region_id', 'level', 'source'))
    with engine.begin() as conn:
        conn.exec_driver_sql('PRAGMA foreign_keys=off')
        conn.exec_driver_sql('DROP TABLE IF EXISTS "local_availability__baru"')
        conn.exec_driver_sql(_ddl_lokal_sqlite(
            'local_availability__baru', lebar, dengan_status))
        conn.exec_driver_sql(
            f'INSERT INTO "local_availability__baru" ({daftar}) '
            f'SELECT {daftar} FROM "local_availability"')
        conn.exec_driver_sql('DROP TABLE "local_availability"')
        conn.exec_driver_sql(
            'ALTER TABLE "local_availability__baru" '
            'RENAME TO "local_availability"')
        conn.exec_driver_sql(
            'CREATE INDEX ix_local_availability_ingredient_id '
            'ON local_availability (ingredient_id)')
        conn.exec_driver_sql(
            'CREATE INDEX ix_local_availability_region_id '
            'ON local_availability (region_id)')
        conn.exec_driver_sql('PRAGMA foreign_keys=on')


def _rencana(engine, sqlite: bool) -> list[str]:
    aksi: list[str] = []
    kolom_lokal = {c['name'] for c in inspect(engine).get_columns('local_availability')}
    kolom_musim = {c['name'] for c in inspect(engine).get_columns('seasonal_availability')}

    if sqlite:
        tipe = _tipe(engine, 'local_availability', 'level')
        if 'data_status' not in kolom_lokal or tipe != f'VARCHAR({LEBAR_LOKAL_BARU})':
            aksi.append('local_availability: rebuild (level VARCHAR(13), +data_status)')
        for k in KOLOM_BARU['seasonal_availability']:
            if k not in kolom_musim:
                aksi.append(f'seasonal_availability: +kolom {k}')
        return aksi

    for k in KOLOM_BARU['local_availability']:
        if k not in kolom_lokal:
            aksi.append(
                f'local_availability: ALTER TABLE local_availability '
                f'ADD COLUMN {k} {KOLOM_BARU["local_availability"][k]} NULL')
    tipe_lokal = _tipe(engine, 'local_availability', 'level')
    if not all(v.upper() in tipe_lokal for v in ('NOT_AVAILABLE', 'UNKNOWN')):
        nilai = ', '.join(f"'{v}'" for v in ENUM_LOKAL)
        aksi.append(
            f"local_availability: ALTER TABLE local_availability MODIFY level "
            f"ENUM({nilai}) NOT NULL DEFAULT 'available'")
    for k in KOLOM_BARU['seasonal_availability']:
        if k not in kolom_musim:
            aksi.append(
                f'seasonal_availability: ALTER TABLE seasonal_availability '
                f'ADD COLUMN {k} {KOLOM_BARU["seasonal_availability"][k]} NULL')
    tipe_musim = _tipe(engine, 'seasonal_availability', 'status')
    if 'UNKNOWN' not in tipe_musim:
        nilai = ', '.join(f"'{v}'" for v in ENUM_MUSIM)
        aksi.append(
            f"seasonal_availability: ALTER TABLE seasonal_availability MODIFY status "
            f"ENUM({nilai}) NOT NULL DEFAULT 'in_season'")
    return aksi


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
    if 'local_availability' not in ada or 'seasonal_availability' not in ada:
        print('GAGAL: tabel ketersediaan tidak ada. Database salah?')
        return 2

    if a.rollback:
        return _rollback(engine, url)

    sqlite = url.startswith('sqlite')
    aksi = _rencana(engine, sqlite)
    if not aksi:
        print('Skema sudah mutakhir.')
        return 0
    for x in aksi:
        print(f'  {x}')

    if not a.apply:
        print('\nPratinjau saja. Jalankan dengan --apply untuk menulis.')
        return 0
    if not sqlite:
        print('GAGAL: penerapan otomatis hanya untuk SQLite. Backup dan uji '
              'ALTER di atas secara manual pada MySQL/TiDB.')
        return 4

    path = _path_sqlite(url)
    if path is None or not path.exists():
        print(f'GAGAL: database tidak ada di {path}')
        return 2
    cadangan = path.with_suffix(f'.bak-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}')
    shutil.copy2(path, cadangan)
    print(f'Backup: {cadangan}')

    sebelum = _hitung(engine, ada)
    digest_lokal = _digest(
        engine, 'local_availability',
        ['id', 'ingredient_id', 'region_id', 'level', 'source'])
    digest_musim = _digest(
        engine, 'seasonal_availability', ['id', 'ingredient_id', 'month', 'status'])

    perlu_rebuild = (
        'data_status' not in {c['name'] for c in inspect(engine).get_columns('local_availability')}
        or _tipe(engine, 'local_availability', 'level') != f'VARCHAR({LEBAR_LOKAL_BARU})'
    )
    if perlu_rebuild:
        _rebuild_lokal_sqlite(engine, lebar=LEBAR_LOKAL_BARU, dengan_status=True)
    else:
        kolom_lokal = {c['name'] for c in inspect(engine).get_columns('local_availability')}
        if 'data_status' not in kolom_lokal:
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    'ALTER TABLE local_availability '
                    'ADD COLUMN data_status VARCHAR(24)')
    kolom_musim = {c['name'] for c in inspect(engine).get_columns('seasonal_availability')}
    for k, tipe in KOLOM_BARU['seasonal_availability'].items():
        if k not in kolom_musim:
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    f'ALTER TABLE seasonal_availability ADD COLUMN {k} {tipe}')

    gagal = []
    kolom_lokal2 = {c['name'] for c in inspect(engine).get_columns('local_availability')}
    kolom_musim2 = {c['name'] for c in inspect(engine).get_columns('seasonal_availability')}
    for k in KOLOM_BARU['local_availability']:
        if k not in kolom_lokal2:
            gagal.append(f'local_availability: kolom {k} tidak terbentuk')
    for k in KOLOM_BARU['seasonal_availability']:
        if k not in kolom_musim2:
            gagal.append(f'seasonal_availability: kolom {k} tidak terbentuk')
    if _tipe(engine, 'local_availability', 'level') != f'VARCHAR({LEBAR_LOKAL_BARU})':
        gagal.append('local_availability.level bukan VARCHAR(13)')

    sesudah = _hitung(engine, ada)
    for t, n in sebelum.items():
        if sesudah[t] != n:
            gagal.append(f'{t}: baris {n} -> {sesudah[t]}')
    if _digest(engine, 'local_availability',
               ['id', 'ingredient_id', 'region_id', 'level', 'source']) != digest_lokal:
        gagal.append('nilai local_availability berubah')
    if _digest(engine, 'seasonal_availability',
               ['id', 'ingredient_id', 'month', 'status']) != digest_musim:
        gagal.append('nilai seasonal_availability berubah')

    with engine.connect() as conn:
        if conn.execute(text('PRAGMA integrity_check')).scalar() != 'ok':
            gagal.append('integrity_check gagal')
        if conn.execute(text('PRAGMA foreign_key_check')).fetchall():
            gagal.append('foreign_key_check gagal')

    if gagal:
        for g in gagal:
            print(f'GAGAL: {g}')
        return 3
    print(f'OK: skema Tahap 4 terbentuk; {len(sebelum)} tabel tidak berubah '
          f'jumlah barisnya dan nilai ketersediaan lama utuh.')
    return 0


def _rollback(engine, url: str) -> int:
    sqlite = url.startswith('sqlite')
    if not sqlite:
        print('GAGAL: rollback otomatis hanya untuk SQLite.')
        return 4

    kolom_lokal = {c['name'] for c in inspect(engine).get_columns('local_availability')}
    kolom_musim = {c['name'] for c in inspect(engine).get_columns('seasonal_availability')}
    perlu_lokal = (
        'data_status' in kolom_lokal
        or _tipe(engine, 'local_availability', 'level') != f'VARCHAR({LEBAR_LOKAL_LAMA})'
    )
    buang_musim = [k for k in KOLOM_BARU['seasonal_availability'] if k in kolom_musim]
    if not perlu_lokal and not buang_musim:
        print('Tidak ada objek Tahap 4 yang perlu dibuang.')
        return 0

    if perlu_lokal:
        _rebuild_lokal_sqlite(engine, lebar=LEBAR_LOKAL_LAMA, dengan_status=False)
    for k in buang_musim:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                f'ALTER TABLE seasonal_availability DROP COLUMN {k}')

    kolom_lokal2 = {c['name'] for c in inspect(engine).get_columns('local_availability')}
    kolom_musim2 = {c['name'] for c in inspect(engine).get_columns('seasonal_availability')}
    if any(k in kolom_lokal2 for k in KOLOM_BARU['local_availability']):
        print('GAGAL: kolom local_availability Tahap 4 masih ada')
        return 3
    if any(k in kolom_musim2 for k in KOLOM_BARU['seasonal_availability']):
        print('GAGAL: kolom seasonal_availability Tahap 4 masih ada')
        return 3
    if sqlite:
        with engine.connect() as conn:
            if conn.execute(text('PRAGMA integrity_check')).scalar() != 'ok':
                print('GAGAL: integrity_check setelah rollback')
                return 3
    print('Rollback OK: skema ketersediaan kembali ke bentuk sebelumnya.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
