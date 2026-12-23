"""Remediasi data kualitas harga Stage 5B.3.24 (aditif, non-destruktif).

- E2: perbarui harga placeholder yang memiliki padanan nyata di sumber
  SISKAPERBAPO (harga, satuan, lokasi, tanggal, URL). Harga lama tetap
  tersimpan di `price_history`; status tetap pending/UNVERIFIED.
- E1/E3/E4/E5 hanya diaudit (tidak memaksa pemetaan/konversi/verifikasi).

Pemakaian:
    python scripts/remediate_5b324_price_quality.py --db-url sqlite:///... [--apply]
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.models  # noqa: E402,F401
from app.models.catalog import Ingredient  # noqa: E402
from app.models.enums import PriceStatus  # noqa: E402
from app.models.price import Price, PriceHistory, ScrapedPrice  # noqa: E402

# Padanan hanya bila nama komoditas dan bahan benar-benar sama maknanya.
# Sengaja kecil: pemetaan lain tidak dipaksakan.
PADANAN_TERVERIFIKASI: tuple[tuple[str, str, str], ...] = (
    # (nama bahan, komoditas SISKAPERBAPO, wilayah)
    ("Ikan teri", "Ikan Asin Teri", "Kabupaten Madiun"),
)


def _apply(db: Session) -> list[dict]:
    hasil: list[dict] = []
    for nama_bahan, komoditas, wilayah in PADANAN_TERVERIFIKASI:
        ing = db.scalar(select(Ingredient).where(Ingredient.name == nama_bahan))
        scraped = db.scalar(
            select(ScrapedPrice).where(
                ScrapedPrice.komoditas == komoditas,
                ScrapedPrice.wilayah == wilayah,
                ScrapedPrice.status == PriceStatus.PENDING,
                ScrapedPrice.normalized_price.is_not(None),
            )
        )
        if ing is None or scraped is None:
            continue
        price = db.scalar(
            select(Price).where(
                Price.ingredient_id == ing.id,
                Price.status == PriceStatus.PENDING,
            )
        )
        if price is None:
            continue
        source_text = (
            f"SISKAPERBAPO Jatim: {komoditas}, {wilayah}, "
            f"{scraped.tanggal.isoformat()}"
        )
        if price.source == source_text[:150]:
            continue  # idempoten
        old = {
            "price": float(price.price),
            "unit": price.unit,
            "source": price.source,
            "source_date": price.source_date.isoformat() if price.source_date else None,
        }
        price.price = scraped.harga
        price.unit = scraped.normalized_unit or "kg"
        price.original_price = scraped.original_price or scraped.harga
        price.original_unit = scraped.original_unit or scraped.satuan
        price.normalized_price = scraped.normalized_price
        price.normalized_unit = scraped.normalized_unit
        price.source = source_text[:150]
        price.source_name = scraped.source_name or source_text
        price.source_url = scraped.source_url
        price.source_date = scraped.tanggal
        price.recorded_date = scraped.tanggal
        price.location = wilayah
        price.wilayah_administratif = wilayah
        price.expires_at = scraped.tanggal + timedelta(days=90)
        # UNVERIFIED tetap; tidak otomatis VERIFIED/approved.
        price.verification_status = "UNVERIFIED"
        price.status = PriceStatus.PENDING
        db.add(
            PriceHistory(
                price_id=price.id,
                ingredient_id=price.ingredient_id,
                region_id=price.region_id,
                price=price.price,
                unit=price.unit,
                recorded_date=price.recorded_date,
                source=price.source,
                source_type=price.source_type,
                status=price.status.value,
                action="changed",
                changed_by=None,
            )
        )
        hasil.append({"price_id": price.id, "ingredient": nama_bahan, "old": old,
                      "new": {"price": float(price.price), "unit": price.unit,
                              "source": price.source, "source_date": price.source_date.isoformat()}})
    return hasil


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db-url", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    engine = create_engine(args.db_url)
    with Session(engine) as db:
        if not args.apply:
            print("DRY-RUN: tidak ada perubahan ditulis.")
            for nama, komoditas, wilayah in PADANAN_TERVERIFIKASI:
                print(f"  kandidat: {nama} <- {komoditas} ({wilayah})")
            return 0
        hasil = _apply(db)
        db.commit()
    print(f"APPLIED: {len(hasil)} harga placeholder diperbarui.")
    for row in hasil:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
