"""Impor CSV survei harga bahan pangan di warung ke antrean verifikasi admin.

CSV (UTF-8, baris kepala), contoh ada di scripts/contoh_harga_warung.csv:
    tanggal,wilayah,nama_warung,komoditas,satuan,harga,source_url
    2026-12-31,Kabupaten Madiun,Warung Bu Sri,Beras giling,kg,13000,

Baris masuk ke `scraped_prices` dengan source_type WARUNG_SURVEY, status
`pending`, belum dipakai mesin. Admin memetakan bahan & menyetujui lewat
`/admin/harga` (atau POST /api/v1/admin/scraped-prices/{id}/verify).

Pemakaian (dari folder backend):
    python scripts/import_warung_prices.py --csv data_harga_warung.csv
    python scripts/import_warung_prices.py --csv data_harga_warung.csv --apply

Dry-run bawaan hanya memvalidasi CSV, tidak menulis database.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.models  # noqa: E402,F401
from app.core.config import settings  # noqa: E402
from scripts.import_5b323_market_prices import import_ingredient_price_rows  # noqa: E402

SOURCE_TYPE = "WARUNG_SURVEY"
WAJIB = ("tanggal", "wilayah", "nama_warung", "komoditas", "satuan", "harga")


def _first(row: dict[str, str], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def normalize_row(idx: int, raw: dict[str, str]) -> tuple[dict | None, str | None]:
    tanggal = _first(raw, "tanggal", "source_date", "date")
    wilayah = _first(raw, "wilayah", "location", "kabupaten_kota")
    warung = _first(raw, "nama_warung", "warung", "source_name", "source")
    komoditas = _first(raw, "komoditas", "bahan", "nama_bahan")
    satuan = _first(raw, "satuan", "unit", "original_unit")
    harga = _first(raw, "harga", "price")
    missing = [name for name, value in (
        ("tanggal", tanggal), ("wilayah", wilayah), ("nama_warung", warung),
        ("komoditas", komoditas), ("satuan", satuan), ("harga", harga),
    ) if not value]
    if missing:
        return None, f"baris {idx}: kolom wajib kosong: {', '.join(missing)}"
    try:
        date.fromisoformat(tanggal[:10])
    except ValueError:
        return None, f"baris {idx}: tanggal harus YYYY-MM-DD"
    try:
        if float(harga.replace(".", "").replace(",", ".")) <= 0:
            return None, f"baris {idx}: harga harus > 0"
    except ValueError:
        return None, f"baris {idx}: harga bukan angka"
    return {
        "tanggal": tanggal,
        "wilayah": wilayah,
        "komoditas": komoditas,
        "satuan": satuan,
        "harga": harga,
        "source_name": warung,
        "source": f"Survei warung: {warung}",
        "source_url": _first(raw, "source_url", "url"),
        "source_type": SOURCE_TYPE,
    }, None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args()

    if not args.csv.is_file():
        print(f"Berkas CSV tidak ditemukan: {args.csv}")
        return 2
    with args.csv.open(encoding="utf-8-sig", newline="") as handle:
        raw_rows = list(csv.DictReader(handle))

    rows: list[dict] = []
    errors: list[str] = []
    for idx, raw in enumerate(raw_rows, start=2):
        row, error = normalize_row(idx, raw)
        if error:
            errors.append(error)
        elif row is not None:
            rows.append(row)

    if not args.apply:
        print(json.dumps({
            "mode": "dry-run",
            "rows_valid": len(rows),
            "rows_total": len(raw_rows),
            "errors": errors,
            "catatan": "jalankan dengan --apply untuk menulis ke scraped_prices",
        }, ensure_ascii=False, indent=2))
        return 0 if not errors else 1

    engine = create_engine(args.database_url or settings.database_url)
    with Session(engine) as db:
        stats = import_ingredient_price_rows(db, rows, collected_at=datetime.now())
        stats["errors"] = errors + list(stats.get("errors") or [])
    print(json.dumps({"mode": "apply", **stats}, ensure_ascii=False, indent=2))
    return 0 if not stats["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
