"""Migrasi additive: kolom `schools.include_saturday` (default 0).

Jalankan dari folder backend:
    python scripts/migrate_school_saturday.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import inspect, text  # noqa: E402

from app.db.session import Base, engine  # noqa: E402
import app.models  # noqa: E402,F401


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    existing = {col["name"] for col in inspector.get_columns("schools")}
    if "include_saturday" in existing:
        print("kolom include_saturday sudah ada")
        return
    print("kolom_yang_ditambah: ['include_saturday']")
    if not args.apply:
        print("dry-run; jalankan dengan --apply untuk menerapkan")
        return
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE schools ADD COLUMN include_saturday "
                "BOOLEAN NOT NULL DEFAULT 0"
            )
        )
    print("selesai")


if __name__ == "__main__":
    main()
