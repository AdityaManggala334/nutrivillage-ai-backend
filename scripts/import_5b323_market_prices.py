"""Impor idempoten data harga bahan (scraped_prices) & siap santap (market_*).

Dijalankan setelah migrasi 5B.3.23. Tidak membuat/menghapus tabel; baris yang
sudah ada (kunci sama) dilewati. Semua baris baru berstatus UNVERIFIED agar
admin yang memeriksa/menilai; tidak ada VERIFIED otomatis.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models.market import (  # noqa: E402
    MarketMenu,
    MarketPriceObservation,
    MarketPriceStatusHistory,
    MarketVendor,
)
from app.models.price import ScrapedPrice  # noqa: E402
from app.services.price_normalization import (  # noqa: E402
    normalize_ingredient_price,
    normalize_ready_to_eat_price,
)


def _key(*parts) -> str:
    raw = "|".join(str(p or "") for p in parts)
    return "5B323-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _date(value) -> date | None:
    text = (value or "").strip()
    return date.fromisoformat(text[:10]) if text else None


def _int_price(value) -> int:
    text = str(value or "").strip()
    if not text:
        return 0
    # CSV ditulis dengan angka rupiah bulat tanpa pemisah ribuan.
    return int(float(text.replace(",", "")))


def import_ingredient_price_rows(
    db: Session, rows: list[dict], *, collected_at: datetime | None = None
) -> dict:
    """Impor baris harga bahan ke ``scraped_prices`` (unik per tanggal/wilayah/komoditas/satuan)."""
    now = collected_at or datetime.now()
    stats = {"inserted": 0, "skipped": 0, "unnormalized": 0, "errors": []}
    seen_keys: set[tuple] = set()
    for idx, row in enumerate(rows, start=2):
        try:
            tanggal = _date(row.get("tanggal") or row.get("source_date"))
            if tanggal is None:
                raise ValueError("tanggal/source_date wajib untuk harga bahan")
            wilayah = (row.get("wilayah") or row.get("location") or "").strip()
            komoditas = (row.get("komoditas") or "").strip()
            satuan = (row.get("satuan") or row.get("original_unit") or "").strip()
            harga = normalize_ingredient_price(row.get("harga"), satuan)
            if region_missing := not (wilayah and komoditas):
                stats["errors"].append(f"baris {idx}: wilayah/komoditas kosong")
                continue
            del region_missing
            key = (tanggal, wilayah, komoditas, satuan)
            if key in seen_keys:
                stats["skipped"] += 1
                continue
            existing = (
                db.query(ScrapedPrice)
                .filter(
                    ScrapedPrice.tanggal == tanggal,
                    ScrapedPrice.wilayah == wilayah,
                    ScrapedPrice.komoditas == komoditas,
                    ScrapedPrice.satuan == satuan,
                )
                .one_or_none()
            )
            if existing is not None:
                seen_keys.add(key)
                stats["skipped"] += 1
                continue
            seen_keys.add(key)
            if harga["normalized_price"] is None:
                stats["unnormalized"] += 1
            source_name = (row.get("source_name") or row.get("source") or "Sumber tidak diketahui").strip()
            obj = ScrapedPrice(
                tanggal=tanggal,
                wilayah=wilayah,
                komoditas=komoditas,
                satuan=satuan,
                harga=harga["original_price"],
                source=source_name[:150],
                source_url=(row.get("source_url") or "").strip() or None,
                status="pending",
                source_name=source_name[:160],
                source_type=(row.get("source_type") or "OFFICIAL_PORTAL_SCRAPER").strip()[:32],
                source_date=tanggal,
                collected_at=now,
                original_price=harga["original_price"],
                original_unit=harga["original_unit"],
                normalized_price=harga["normalized_price"],
                normalized_unit=harga["normalized_unit"],
                normalization_note=harga["note"],
                location=wilayah[:160],
                verification_status="UNVERIFIED",
                expires_at=tanggal + timedelta(days=90),
            )
            db.add(obj)
            stats["inserted"] += 1
        except Exception as exc:  # noqa: BLE001
            stats["errors"].append(f"baris {idx}: {exc}")
    db.commit()
    return stats


def import_ready_to_eat_rows(
    db: Session, rows: list[dict], *, collected_at: datetime | None = None
) -> dict:
    """Impor vendor/menu/observasi siap santap. Vendor hanya WARUNG_MAKAN."""
    now = collected_at or datetime.now()
    stats = {"vendors_created": 0, "menus_created": 0, "observations_created": 0,
             "skipped": 0, "errors": []}
    vendors: dict[str, MarketVendor] = {}
    menus: dict[tuple[int, str], MarketMenu] = {}
    for idx, row in enumerate(rows, start=2):
        try:
            vendor_name = (row.get("vendor_name") or "").strip()
            if not vendor_name:
                raise ValueError("vendor_name kosong")
            vendor_type = (row.get("vendor_type") or "WARUNG_MAKAN").strip()
            if vendor_type != "WARUNG_MAKAN":
                stats["errors"].append(f"baris {idx}: vendor_type {vendor_type} ditolak (hanya WARUNG_MAKAN)")
                continue
            location = (row.get("location") or row.get("address") or "").strip()
            vkey = _key("vendor", vendor_name, location)
            vendor = vendors.get(vkey)
            if vendor is None:
                vendor = db.query(MarketVendor).filter(MarketVendor.import_key == vkey).one_or_none()
                if vendor is None:
                    source_date = _date(row.get("source_date"))
                    vendor = MarketVendor(
                        import_key=vkey,
                        vendor_name=vendor_name,
                        vendor_type="WARUNG_MAKAN",
                        kabupaten_kota=(row.get("kabupaten_kota") or "").strip() or None,
                        kecamatan=(row.get("kecamatan") or "").strip() or None,
                        desa_kelurahan=(row.get("desa_kelurahan") or "").strip() or None,
                        address=(row.get("address") or "").strip() or None,
                        location=location[:160] or None,
                        wilayah_operasional=(row.get("wilayah_operasional") or "MADIUN_LOCAL").strip(),
                        source_name=(row.get("source_name") or "MenuKuliner.net").strip()[:160],
                        source_url=(row.get("source_url") or "").strip() or None,
                        source_type=(row.get("source_type") or "PUBLIC_WEB_AGGREGATOR").strip()[:32],
                        source_date=source_date,
                        collected_at=now,
                        verification_status="UNVERIFIED",
                        vendor_status="ACTIVE_OBSERVED",
                        notes=(row.get("vendor_notes") or "").strip() or None,
                    )
                    db.add(vendor)
                    db.flush()
                    stats["vendors_created"] += 1
                vendors[vkey] = vendor

            menu_name = (row.get("menu_name") or "").strip()
            if not menu_name:
                raise ValueError("menu_name kosong")
            mkey = _key("menu", vendor.id, menu_name)
            menu = menus.get((vendor.id, menu_name))
            if menu is None:
                menu = (
                    db.query(MarketMenu)
                    .filter(
                        MarketMenu.vendor_id == vendor.id,
                        MarketMenu.vendor_menu_name == menu_name,
                    )
                    .one_or_none()
                )
                if menu is None:
                    menu = MarketMenu(
                        import_key=mkey,
                        vendor_id=vendor.id,
                        vendor_menu_name=menu_name[:200],
                        standardized_menu_name=(row.get("standardized_menu_name") or "").strip() or None,
                        menu_category=(row.get("menu_category") or "OTHER").strip(),
                        menu_form=(row.get("menu_form") or "UNKNOWN").strip(),
                        serving_description=(row.get("serving_description") or "").strip()[:255] or None,
                        portion_weight_g=None,
                        availability_status="AVAILABLE",
                        source_name=(row.get("source_name") or "MenuKuliner.net").strip()[:160],
                        source_url=(row.get("source_url") or "").strip() or None,
                        source_type=(row.get("source_type") or "PUBLIC_WEB_AGGREGATOR").strip()[:32],
                        source_date=_date(row.get("source_date")),
                        collected_at=now,
                        verification_status="UNVERIFIED",
                        notes=None,
                    )
                    db.add(menu)
                    db.flush()
                    stats["menus_created"] += 1
                menus[(vendor.id, menu_name)] = menu

            price = _int_price(row.get("price"))
            unit = (row.get("unit") or "porsi").strip()
            norm = normalize_ready_to_eat_price(price, unit)
            source_date = _date(row.get("source_date"))
            okey = _key(
                "obs", menu.id, source_date, price, unit,
                (row.get("source_url") or "").strip(),
            )
            existing_obs = (
                db.query(MarketPriceObservation)
                .filter(MarketPriceObservation.import_key == okey)
                .one_or_none()
            )
            if existing_obs is not None:
                stats["skipped"] += 1
                continue
            obs = MarketPriceObservation(
                import_key=okey,
                market_menu_id=menu.id,
                observed_price_idr=int(norm["original_price"]),
                original_price=norm["original_price"],
                original_unit=norm["original_unit"],
                normalized_price=norm["normalized_price"],
                normalized_unit=norm["normalized_unit"],
                normalization_note=norm["note"],
                location=(row.get("location") or "").strip()[:160] or None,
                source_name=(row.get("source_name") or "MenuKuliner.net").strip()[:160],
                source_url=(row.get("source_url") or "").strip() or None,
                source_type=(row.get("source_type") or "PUBLIC_WEB_AGGREGATOR").strip()[:32],
                source_date=source_date,
                collected_at=now,
                verification_status="UNVERIFIED",
                expires_at=source_date + timedelta(days=90) if source_date else None,
                notes=(row.get("notes") or "").strip() or None,
            )
            db.add(obs)
            db.flush()
            db.add(MarketPriceStatusHistory(
                observation_id=obs.id,
                from_status=None,
                to_status="UNVERIFIED",
                reason="import_5b323",
                changed_by=None,
            ))
            stats["observations_created"] += 1
        except Exception as exc:  # noqa: BLE001
            stats["errors"].append(f"baris {idx}: {exc}")
    db.commit()
    return stats


def _read_csv(path: str | None) -> list[dict]:
    if not path:
        return []
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--ingredient-csv", default=None)
    parser.add_argument("--ready-csv", default=None)
    parser.add_argument("--collected-at", default=None)
    args = parser.parse_args()

    if args.database_url:
        engine = create_engine(args.database_url)
    else:
        from app.core.config import settings

        engine = create_engine(settings.database_url)
    collected = (
        datetime.fromisoformat(args.collected_at) if args.collected_at else datetime.now()
    )
    out = {}
    with Session(engine) as db:
        if args.ingredient_csv:
            out["ingredient"] = import_ingredient_price_rows(
                db, _read_csv(args.ingredient_csv), collected_at=collected
            )
        if args.ready_csv:
            out["ready_to_eat"] = import_ready_to_eat_rows(
                db, _read_csv(args.ready_csv), collected_at=collected
            )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
