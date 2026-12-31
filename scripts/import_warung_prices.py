"""Impor CSV survei harga bahan pangan di warung ke antrean verifikasi admin.

CSV (UTF-8, baris kepala):
    tanggal,wilayah,nama_warung,komoditas,satuan,harga,source_url
    2026-12-31,Kabupaten Madiun,Warung Bu Sri,Beras giling,kg,13000,

Baris masuk ke `scraped_prices` dengan source_type WARUNG_SURVEY, status
`pending`, belum dipakai mesin. Admin memetakan bahan & menyetujui lewat
`/admin/harga` (atau POST /api/v1/admin/scraped-prices/{id}/verify).

Data survei warung yang sudah disetujui ada di
`data/operasional/harga_warung_approved.csv`.

Pemakaian (dari folder backend):
    python scripts/import_warung_prices.py --csv data/operasional/harga_warung_approved.csv --approved
    python scripts/import_warung_prices.py --csv data/operasional/harga_warung_approved.csv --approved --apply

Mode `--approved` memakai kolom tambahan `kode_bahan` dan `catatan`, lalu
langsung memverifikasi baris sebagai harga `lapangan` approved (butuh admin
aktif di database, mis. dari `BOOTSTRAP_ADMIN_*`). Dry-run bawaan hanya
memvalidasi CSV, tidak menulis database.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.models  # noqa: E402,F401
from app.core.config import settings  # noqa: E402
from app.models.catalog import Ingredient  # noqa: E402
from app.models.enums import PriceStatus  # noqa: E402
from app.models.price import ScrapedPrice  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.services.scraped_price_verification import verify_scraped_price  # noqa: E402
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


def apply_approved_rows(
    db: Session,
    approved_rows: list[tuple[dict, str, str]],
    admin: User,
    *,
    recalculate: bool = True,
) -> dict:
    approved = 0
    skipped = 0
    errors: list[str] = []
    for row, kode, catatan in approved_rows:
        ingredient = db.scalar(
            select(Ingredient).where(Ingredient.code == kode)
        )
        if ingredient is None:
            errors.append(f"kode_bahan {kode} tidak ditemukan")
            continue
        tanggal = date.fromisoformat(row["tanggal"][:10])
        scraped = db.scalar(
            select(ScrapedPrice).where(
                ScrapedPrice.tanggal == tanggal,
                ScrapedPrice.wilayah == row["wilayah"],
                ScrapedPrice.komoditas == row["komoditas"],
                ScrapedPrice.satuan == row["satuan"],
            )
        )
        if scraped is None:
            errors.append(
                f"baris {kode}: data scraped tidak ditemukan setelah impor"
            )
            continue
        if scraped.status == PriceStatus.APPROVED and scraped.price_id:
            skipped += 1
            continue
        verify_scraped_price(
            db,
            scraped,
            status=PriceStatus.APPROVED,
            ingredient_id=ingredient.id,
            note=catatan or "Survei harga warung",
            admin=admin,
            recalculate=False,
        )
        approved += 1
    if recalculate and approved:
        from app.services.engine_data import hitung_gizi_semua_menu

        hitung_gizi_semua_menu(db)
    return {
        "approved": approved,
        "approved_skipped": skipped,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--approved", action="store_true")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args()

    if not args.csv.is_file():
        print(f"Berkas CSV tidak ditemukan: {args.csv}")
        return 2
    with args.csv.open(encoding="utf-8-sig", newline="") as handle:
        raw_rows = list(csv.DictReader(handle))

    rows: list[dict] = []
    approved_rows: list[tuple[dict, str, str]] = []
    errors: list[str] = []
    for idx, raw in enumerate(raw_rows, start=2):
        row, error = normalize_row(idx, raw)
        if error:
            errors.append(error)
        elif row is not None:
            rows.append(row)
            kode = _first(raw, "kode_bahan", "kode", "ingredient_code")
            if args.approved and not kode:
                errors.append(f"baris {idx}: kolom kode_bahan kosong")
            approved_rows.append((row, kode, _first(raw, "catatan", "note")))

    if not args.apply:
        print(json.dumps({
            "mode": "dry-run",
            "rows_valid": len(rows),
            "rows_total": len(raw_rows),
            "approved": args.approved,
            "errors": errors,
            "catatan": "jalankan dengan --apply untuk menulis ke scraped_prices",
        }, ensure_ascii=False, indent=2))
        return 0 if not errors else 1

    engine = create_engine(args.database_url or settings.database_url)
    with Session(engine) as db:
        stats = import_ingredient_price_rows(db, rows, collected_at=datetime.now())
        if args.approved and not errors:
            admin = db.scalar(
                select(User)
                .where(User.role == UserRole.ADMIN, User.is_active.is_(True))
                .order_by(User.id)
            )
            if admin is None:
                stats["errors"] = list(stats.get("errors") or []) + [
                    "admin aktif belum ada; jalankan seed admin/bootstrap dulu"
                ]
            else:
                hasil = apply_approved_rows(db, approved_rows, admin)
                stats["approved"] = hasil["approved"]
                stats["approved_skipped"] = hasil["approved_skipped"]
                stats["errors"] = list(stats.get("errors") or []) + hasil["errors"]
        stats["errors"] = errors + list(stats.get("errors") or [])
    print(json.dumps({"mode": "apply", **stats}, ensure_ascii=False, indent=2))
    return 0 if not stats["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
