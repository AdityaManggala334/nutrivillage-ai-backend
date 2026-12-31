"""Impor massal langkah memasak resep dari CSV (dry-run bawaan).

Format CSV (UTF-8, baris kepala):
    kode_resep,langkah
    M001,"1. Cuci sayuran|2. Rebus hingga matang|3. Sajikan"

Kolom yang dikenali:
- `kode_resep` (alias `id_resep`, `kode`, `code`) -> `recipes.code`
- `langkah` (alias `steps`, `cara_masak`) -> dipisah `|` atau baris baru

Contoh:
    python scripts/import_recipe_steps.py --csv langkah.csv            # dry-run
    python scripts/import_recipe_steps.py --csv langkah.csv --apply    # tulis
    python scripts/import_recipe_steps.py --csv langkah.csv --apply \
        --database-url sqlite:////tmp/opencode/salinan.db
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.models  # noqa: E402,F401
from app.core.config import settings  # noqa: E402
from app.models.recipe import Recipe  # noqa: E402

KODE_KEYS = ("kode_resep", "id_resep", "kode", "code")
LANGKAH_KEYS = ("langkah", "steps", "cara_masak")


def _get(row: dict[str, str], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def parse_langkah(raw: str) -> list[str]:
    parts = raw.replace("\r\n", "\n").replace("\r", "\n").split("|")
    steps: list[str] = []
    for part in parts:
        for line in part.split("\n"):
            text = line.strip()
            if text:
                steps.append(text)
    return steps


def run(db: Session, rows: list[dict[str, str]], *, apply: bool) -> dict:
    updated = 0
    unchanged = 0
    skipped = 0
    errors: list[str] = []
    seen: set[str] = set()
    for idx, row in enumerate(rows, start=2):
        kode = _get(row, KODE_KEYS)
        raw = _get(row, LANGKAH_KEYS)
        if not kode:
            errors.append(f"baris {idx}: kode_resep kosong")
            continue
        if kode in seen:
            errors.append(f"baris {idx}: kode {kode} duplikat di CSV")
            continue
        seen.add(kode)
        recipe = db.scalar(select(Recipe).where(Recipe.code == kode))
        if recipe is None:
            errors.append(f"baris {idx}: resep {kode} tidak ditemukan")
            continue
        steps = parse_langkah(raw)
        if not steps:
            skipped += 1
            continue
        if list(recipe.steps or []) == steps:
            unchanged += 1
            continue
        updated += 1
        if apply:
            recipe.steps = steps
    if apply:
        db.commit()
    return {
        "mode": "apply" if apply else "dry-run",
        "rows": len(rows),
        "updated": updated,
        "unchanged": unchanged,
        "skipped": skipped,
        "errors": errors,
    }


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
        rows = list(csv.DictReader(handle))

    engine = create_engine(args.database_url or settings.database_url)
    with Session(engine) as db:
        hasil = run(db, rows, apply=args.apply)
    print(json.dumps(hasil, ensure_ascii=False, indent=2))
    return 1 if hasil["errors"] and hasil["updated"] == 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
