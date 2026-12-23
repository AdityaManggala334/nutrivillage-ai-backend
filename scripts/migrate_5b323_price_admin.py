"""Migrasi additive Stage 5B.3.23: metadata harga, normalisasi, market_* (siap santap).

Hanya menambah kolom/tabel/index dan mengisi kolom baru dari data yang sudah
ada. Tidak menghapus/mengubah kolom atau baris lama. Diuji untuk SQLite;
dialek lain belum diuji.

    python scripts/migrate_5b323_price_admin.py            # dry-run
    python scripts/migrate_5b323_price_admin.py --apply
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, inspect, text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.models.market import (  # noqa: E402
    MarketMenu,
    MarketPriceObservation,
    MarketPriceStatusHistory,
    MarketVendor,
)
from app.services.price_normalization import normalize_ingredient_price  # noqa: E402

PRICE_COLUMNS: list[tuple[str, str]] = [
    ("source_name", "VARCHAR(160)"),
    ("source_date", "DATE"),
    ("collected_at", "DATETIME"),
    ("original_price", "NUMERIC(14, 4)"),
    ("original_unit", "VARCHAR(40)"),
    ("normalized_price", "NUMERIC(14, 4)"),
    ("normalized_unit", "VARCHAR(40)"),
    ("location", "VARCHAR(160)"),
    ("verification_status", "VARCHAR(16)"),
    ("expires_at", "DATE"),
    ("normalization_note", "VARCHAR(255)"),
    ("import_key", "VARCHAR(120)"),
    ("is_active", "BOOLEAN NOT NULL DEFAULT 1"),
]

SCRAPED_COLUMNS: list[tuple[str, str]] = [
    ("source_name", "VARCHAR(160)"),
    ("source_type", "VARCHAR(32)"),
    ("source_date", "DATE"),
    ("collected_at", "DATETIME"),
    ("original_price", "NUMERIC(14, 4)"),
    ("original_unit", "VARCHAR(40)"),
    ("normalized_price", "NUMERIC(14, 4)"),
    ("normalized_unit", "VARCHAR(40)"),
    ("location", "VARCHAR(160)"),
    ("verification_status", "VARCHAR(16)"),
    ("expires_at", "DATE"),
    ("normalization_note", "VARCHAR(255)"),
]

NEW_TABLES = [
    MarketVendor.__table__,
    MarketMenu.__table__,
    MarketPriceObservation.__table__,
    MarketPriceStatusHistory.__table__,
]


def _columns(engine, table: str) -> set[str]:
    if table not in inspect(engine).get_table_names():
        return set()
    return {c["name"] for c in inspect(engine).get_columns(table)}


def _backfill(engine) -> dict:
    stats = {"prices_updated": 0, "scraped_updated": 0, "prices_normalized": 0,
             "scraped_normalized": 0, "scraped_unnormalized": 0, "prices_unnormalized": 0}
    with engine.begin() as conn:
        if "prices" in inspect(engine).get_table_names():
            conn.execute(text("""
                UPDATE prices SET
                  verification_status = COALESCE(verification_status, CASE
                    WHEN lower(COALESCE(data_status,'')) = 'verified' THEN 'VERIFIED'
                    WHEN lower(COALESCE(data_status,'')) = 'reviewed' THEN 'REVIEWED'
                    WHEN lower(COALESCE(data_status,'')) = 'unverified' THEN 'UNVERIFIED'
                    WHEN status = 'approved' THEN 'REVIEWED'
                    WHEN status = 'rejected' THEN 'REJECTED'
                    ELSE 'UNVERIFIED' END),
                  source_name = COALESCE(source_name, substr(source, 1, 160)),
                  original_price = COALESCE(original_price, price),
                  original_unit = COALESCE(original_unit, unit),
                  location = COALESCE(location, wilayah_administratif),
                  is_active = COALESCE(is_active, 1)
            """))
            conn.execute(text("""
                UPDATE prices SET source_date = recorded_date
                WHERE source_date IS NULL AND dataset_version <> 'LEGACY'
            """))
            conn.execute(text("""
                UPDATE prices SET expires_at = date(source_date, '+90 days')
                WHERE expires_at IS NULL AND source_date IS NOT NULL
            """))
        if "scraped_prices" in inspect(engine).get_table_names():
            scraped_cols = {c["name"] for c in inspect(engine).get_columns("scraped_prices")}
            status_case = (
                """CASE
                    WHEN status = 'approved' THEN 'REVIEWED'
                    WHEN status = 'rejected' THEN 'REJECTED'
                    ELSE 'UNVERIFIED' END"""
                if "status" in scraped_cols else "'UNVERIFIED'"
            )
            conn.execute(text(f"""
                UPDATE scraped_prices SET
                  source_name = COALESCE(source_name, source),
                  source_type = COALESCE(source_type, 'OFFICIAL_PORTAL_SCRAPER'),
                  source_date = COALESCE(source_date, tanggal),
                  collected_at = COALESCE(collected_at, created_at),
                  original_price = COALESCE(original_price, harga),
                  original_unit = COALESCE(original_unit, satuan),
                  location = COALESCE(location, wilayah),
                  verification_status = COALESCE(verification_status, {status_case}),
                  expires_at = COALESCE(expires_at, date(tanggal, '+90 days'))
            """))

        if "prices" in inspect(engine).get_table_names():
            rows = conn.execute(text(
                "SELECT id, original_price, original_unit, normalized_price "
                "FROM prices WHERE original_price IS NOT NULL AND normalized_price IS NULL"
            )).fetchall()
            for rid, op, ou, _ in rows:
                try:
                    norm = normalize_ingredient_price(op, ou)
                except ValueError:
                    continue
                if norm["normalized_price"] is not None:
                    conn.execute(text(
                        "UPDATE prices SET normalized_price=:np, normalized_unit=:nu, "
                        "normalization_note=:note WHERE id=:id"
                    ), {"np": str(norm["normalized_price"]), "nu": norm["normalized_unit"],
                        "note": norm["note"], "id": rid})
                    stats["prices_normalized"] += 1
                else:
                    conn.execute(text(
                        "UPDATE prices SET normalization_note=:note WHERE id=:id"
                    ), {"note": norm["note"], "id": rid})
                    stats["prices_unnormalized"] += 1
            stats["prices_updated"] = conn.execute(
                text("SELECT count(*) FROM prices WHERE verification_status IS NOT NULL")
            ).scalar()
        if "scraped_prices" in inspect(engine).get_table_names():
            rows = conn.execute(text(
                "SELECT id, original_price, original_unit FROM scraped_prices "
                "WHERE original_price IS NOT NULL AND normalized_price IS NULL"
            )).fetchall()
            for rid, op, ou in rows:
                try:
                    norm = normalize_ingredient_price(op, ou)
                except ValueError:
                    continue
                if norm["normalized_price"] is not None:
                    conn.execute(text(
                        "UPDATE scraped_prices SET normalized_price=:np, normalized_unit=:nu, "
                        "normalization_note=:note WHERE id=:id"
                    ), {"np": str(norm["normalized_price"]), "nu": norm["normalized_unit"],
                        "note": norm["note"], "id": rid})
                    stats["scraped_normalized"] += 1
                else:
                    conn.execute(text(
                        "UPDATE scraped_prices SET normalization_note=:note WHERE id=:id"
                    ), {"note": norm["note"], "id": rid})
                    stats["scraped_unnormalized"] += 1
            stats["scraped_updated"] = conn.execute(
                text("SELECT count(*) FROM scraped_prices WHERE verification_status IS NOT NULL")
            ).scalar()
    return stats


def migrate(database_url: str, *, apply: bool = False, backfill: bool = True) -> dict:
    if not database_url.startswith("sqlite:///"):
        raise SystemExit("Script ini hanya diuji untuk SQLite; database URL bukan SQLite.")
    engine = create_engine(database_url)
    existing_tables = set(inspect(engine).get_table_names())
    price_cols = _columns(engine, "prices")
    scraped_cols = _columns(engine, "scraped_prices")
    add_prices = [(n, ddl) for n, ddl in PRICE_COLUMNS if n not in price_cols]
    add_scraped = [(n, ddl) for n, ddl in SCRAPED_COLUMNS if n not in scraped_cols]
    missing_tables = [t.name for t in NEW_TABLES if t.name not in existing_tables]
    summary = {
        "database_url": database_url,
        "apply": apply,
        "prices_columns_to_add": [n for n, _ in add_prices],
        "scraped_prices_columns_to_add": [n for n, _ in add_scraped],
        "tables_to_create": missing_tables,
    }
    if not apply:
        return summary

    with engine.begin() as conn:
        if "prices" in existing_tables:
            for name, ddl in add_prices:
                conn.execute(text(f'ALTER TABLE "prices" ADD COLUMN "{name}" {ddl}'))
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_prices_import_key "
                "ON prices(import_key)"
            ))
        if "scraped_prices" in existing_tables:
            for name, ddl in add_scraped:
                conn.execute(text(f'ALTER TABLE "scraped_prices" ADD COLUMN "{name}" {ddl}'))
    for table in NEW_TABLES:
        table.create(bind=engine, checkfirst=True)

    summary["backfill"] = _backfill(engine) if backfill else {}
    summary["tables_after"] = sorted(
        t for t in inspect(engine).get_table_names() if t.startswith("market_")
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--no-backfill", action="store_true")
    parser.add_argument("--database-url", default=settings.database_url)
    args = parser.parse_args()
    result = migrate(args.database_url, apply=args.apply, backfill=not args.no_backfill)
    import json

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not args.apply:
        print("dry-run; jalankan dengan --apply untuk menerapkan")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
