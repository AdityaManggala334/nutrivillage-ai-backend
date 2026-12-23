"""Migrasi additive verifikasi harga scraping (SQLite/MySQL).

Menambah kolom status verifikasi, pemetaan bahan, dan tautan ke `prices`
pada tabel `scraped_prices` tanpa menghapus data yang sudah ada.

Jalankan dari folder backend:
    python scripts/migrate_scraped_prices_verification.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import inspect, text  # noqa: E402

from app.db.session import Base, engine  # noqa: E402
import app.models  # noqa: E402,F401

COLUMNS: list[tuple[str, str]] = [
    ("status", "VARCHAR(16) NOT NULL DEFAULT 'pending'"),
    ("ingredient_id", "INTEGER NULL REFERENCES ingredients(id) ON DELETE SET NULL"),
    ("verified_by", "INTEGER NULL REFERENCES users(id) ON DELETE SET NULL"),
    ("verified_at", "DATETIME NULL"),
    ("verification_note", "VARCHAR(255) NULL"),
    ("price_id", "INTEGER NULL REFERENCES prices(id) ON DELETE SET NULL"),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    if "scraped_prices" not in inspector.get_table_names():
        print("tabel scraped_prices belum ada; create_all sudah membuatnya")
        return

    existing = {col["name"] for col in inspector.get_columns("scraped_prices")}
    missing = [(name, ddl) for name, ddl in COLUMNS if name not in existing]
    print("kolom_yang_ditambah:", [name for name, _ in missing])
    if not args.apply:
        print("dry-run; jalankan dengan --apply untuk menerapkan")
        return

    with engine.begin() as conn:
        for name, ddl in missing:
            conn.execute(text(f"ALTER TABLE scraped_prices ADD COLUMN {name} {ddl}"))

    # Isi saran pemetaan untuk baris pending lama yang belum punya bahan.
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.models.price import ScrapedPrice
    from app.services.siskaperbapo import saran_bahan

    with Session(engine) as session:
        saran = saran_bahan(session)
        diperbarui = 0
        for row in session.scalars(
            select(ScrapedPrice).where(
                ScrapedPrice.status == "pending",
                ScrapedPrice.ingredient_id.is_(None),
            )
        ):
            saran_id = saran.get(row.komoditas)
            if saran_id is not None:
                row.ingredient_id = saran_id
                diperbarui += 1
        session.commit()
    print(
        "selesai; total kolom:",
        len(existing) + len(missing),
        "saran_bahan_diisi:",
        diperbarui,
    )


if __name__ == "__main__":
    main()
