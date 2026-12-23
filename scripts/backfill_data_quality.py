"""Backfill metadata kualitas data (Stage 5B.2A.2.6) — SQLite salinan.

Contoh::

    python scripts/backfill_data_quality.py --url sqlite:////tmp/opencode/copy.db
    python scripts/backfill_data_quality.py --url sqlite:////tmp/opencode/copy.db --apply \
        --report-out /tmp/opencode/backfill_report.json

Skrip menolak database development asli ``~/.nutrivillage/nv_demo.db`` guna
mencegah perubahan tanpa salinan. Hanya kolom metadata yang diisi; nilai gizi,
harga, resep, kuantitas, BDD, density, dan ketersediaan tidak diubah.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.services.backfill_data_quality import (  # noqa: E402
    audit_data, backfill_data_quality,
)

REAL_DEV_DB = (Path.home() / '.nutrivillage' / 'nv_demo.db').resolve()


def _path_sqlite(url: str) -> Path | None:
    if not url.startswith('sqlite:///'):
        return None
    return Path(url[len('sqlite:///'):]).resolve()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--url', default=None, help='override DATABASE_URL (wajib SQLite)')
    p.add_argument('--db', default=None, help='path file SQLite (alternatif --url)')
    p.add_argument('--apply', action='store_true', help='tulis perubahan (default pratinjau)')
    p.add_argument('--report-out', default=None, help='simpan laporan JSON lengkap')
    a = p.parse_args()

    if a.db:
        url = 'sqlite:///' + str(Path(a.db).expanduser().resolve())
    else:
        if a.url:
            url = a.url
        else:
            from app.core.config import settings
            url = settings.database_url
    path = _path_sqlite(url)
    if path is None:
        print('GAGAL: hanya mendukung SQLite (sqlite:////path/file.db).')
        return 2
    if not path.exists():
        print(f'GAGAL: database tidak ada di {path}')
        return 2
    if path == REAL_DEV_DB:
        print(f'GAGAL: {path} adalah database development asli; jalankan pada salinan.')
        return 3

    engine = create_engine(url)
    with engine.connect() as conn:
        integritas = conn.execute(text('PRAGMA integrity_check')).scalar()
        fk = conn.execute(text('PRAGMA foreign_key_check')).fetchall()
    if integritas != 'ok' or fk:
        print(f'GAGAL: integritas awal tidak baik: {integritas}, FK={len(fk)}')
        return 4

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        if not a.apply:
            laporan = backfill_data_quality(session, apply=False)
            print(json.dumps({
                'mode': 'pratinjau',
                'target': str(path),
                'audit': audit_data(session),
                'ringkasan_perubahan': laporan['ringkasan_perubahan'],
                'ditambah': laporan['ditambah'],
                'dilewati': laporan['dilewati'],
            }, ensure_ascii=False, indent=2))
            return 0

        laporan = backfill_data_quality(session, apply=True)

    with engine.connect() as conn:
        integritas2 = conn.execute(text('PRAGMA integrity_check')).scalar()
        fk2 = conn.execute(text('PRAGMA foreign_key_check')).fetchall()

    ringkas = {
        'mode': 'apply',
        'target': str(path),
        'jumlah_perubahan': laporan['jumlah_perubahan'],
        'jumlah_ditambah': laporan['jumlah_ditambah'],
        'jumlah_dilewati': laporan['jumlah_dilewati'],
        'ringkasan_perubahan': laporan['ringkasan_perubahan'],
        'ditambah': laporan['ditambah'],
        'dilewati': laporan['dilewati'],
        'nilai_tidak_berubah': laporan['nilai_tidak_berubah'],
        'integritas': integritas2,
        'foreign_key_errors': len(fk2),
    }
    if a.report_out:
        Path(a.report_out).write_text(
            json.dumps(laporan, ensure_ascii=False, indent=2, default=str),
            encoding='utf-8',
        )
    print(json.dumps(ringkas, ensure_ascii=False, indent=2))
    if integritas2 != 'ok' or fk2 or not laporan['nilai_tidak_berubah']:
        return 5
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
