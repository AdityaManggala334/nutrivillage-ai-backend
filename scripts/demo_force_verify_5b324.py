"""DEMO ONLY: paksa verifikasi harga placeholder & kelayakan resep (Stage 5B.3.24).

Dipakai atas permintaan eksplisit pengguna untuk mode demo. BUKAN verifikasi
berbasis bukti:
- 51 harga pending UNVERIFIED -> approved + REVIEWED (catatan DEMO_FORCE_VERIFY)
- 120 resep aktif FINAL_5B311 -> eligibility DEVELOPMENT_CALCULATION,
  status kualitas B_siap_dengan_catatan (catatan asli ditambah penanda DEMO)
- hitung ulang gizi/biaya menu setelah perubahan.
Backup wajib dibuat sebelum menjalankan script ini.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app.models  # noqa: E402,F401
from app.models.enums import (  # noqa: E402
    PriceStatus, PriceVerificationStatus, VerificationStatus,
)
from app.models.price import Price, PriceHistory, PriceVerification  # noqa: E402
from app.models.recipe import Recipe  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.engine_data import hitung_gizi_semua_menu  # noqa: E402
from app.services.price_normalization import normalize_ingredient_price  # noqa: E402

NOTE = "DEMO_FORCE_VERIFY_5B324: dipaksa untuk demo, bukan verifikasi berbasis bukti"


def run(db: Session) -> dict:
    admin = db.scalar(select(User).where(User.email == "admin@nutrivillage.id"))
    admin_id = admin.id if admin else None
    changed_prices = 0
    for price in db.scalars(select(Price).where(Price.status == PriceStatus.PENDING)).all():
        if price.normalized_price is None or price.normalized_unit is None:
            orig_price = price.original_price if price.original_price is not None else price.price
            orig_unit = price.original_unit or price.unit
            norm = normalize_ingredient_price(orig_price, orig_unit)
            price.original_price = norm["original_price"]
            price.original_unit = norm["original_unit"]
            price.normalized_price = norm["normalized_price"]
            price.normalized_unit = norm["normalized_unit"]
            price.normalization_note = norm["note"]
        price.status = PriceStatus.APPROVED
        price.verification_status = VerificationStatus.REVIEWED.value
        if not price.is_active:
            price.is_active = True
        db.add(PriceVerification(
            price_id=price.id, admin_id=admin_id,
            status=PriceVerificationStatus.APPROVED,
            note=NOTE[:255],
        ))
        db.flush()
        db.add(PriceHistory(
            price_id=price.id, ingredient_id=price.ingredient_id,
            region_id=price.region_id, price=price.price, unit=price.unit,
            recorded_date=price.recorded_date, source=price.source,
            source_type=price.source_type, status=price.status.value,
            action="changed", changed_by=admin_id,
        ))
        changed_prices += 1

    changed_recipes = 0
    recipes = db.scalars(
        select(Recipe).where(
            Recipe.dataset_version == "FINAL_5B311",
            Recipe.is_active.is_(True),
        )
    ).all()
    for r in recipes:
        if r.eligibility_resep == "DEVELOPMENT_CALCULATION":
            continue
        r.eligibility_resep = "DEVELOPMENT_CALCULATION"
        r.status_kualitas_resep_final = "B_siap_dengan_catatan"
        if NOTE not in (r.catatan_final or ""):
            r.catatan_final = ((r.catatan_final + " ") if r.catatan_final else "") + f"[{NOTE}]"
        changed_recipes += 1

    db.commit()
    updated = hitung_gizi_semua_menu(db)
    db.commit()
    return {
        "changed_prices": changed_prices,
        "changed_recipes": changed_recipes,
        "menus_recalculated": updated,
        "executed_at": datetime.now().isoformat(timespec="seconds"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-url", required=True)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    engine = create_engine(args.db_url)
    with Session(engine) as db:
        if not args.apply:
            pending = db.query(Price).filter(Price.status == PriceStatus.PENDING).count()
            rec = db.query(Recipe).filter(
                Recipe.dataset_version == "FINAL_5B311",
                Recipe.is_active.is_(True),
                Recipe.eligibility_resep != "DEVELOPMENT_CALCULATION",
            ).count()
            print({"dry_run": True, "pending_prices": pending, "recipes_to_unlock": rec})
            return 0
        result = run(db)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
