"""Verifikasi admin atas harga hasil scraping SISKAPERBAPO.

Saat admin menyetujui baris yang sudah dipetakan ke bahan menu dan satuannya
kg/liter, baris itu disalin/diperbarui ke tabel `prices` berstatus approved
lalu biaya menu dihitung ulang (`hitung_gizi_semua_menu`), sehingga
rekomendasi berikutnya langsung memakai harga terverifikasi tersebut.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Ingredient, Region
from app.models.enums import (
    PriceSourceType,
    PriceStatus,
    PriceVerificationStatus,
)
from app.models.price import (
    Price,
    PriceHistory,
    PriceVerification,
    ScrapedPrice,
)
from app.models.user import User
from app.services.engine_data import hitung_gizi_semua_menu
from app.services.price_normalization import normalize_ingredient_price
from app.services.siskaperbapo import SOURCE_URL, kode_wilayah, now_wib


class VerificationError(ValueError):
    """Permintaan verifikasi tidak valid (bukan galat server)."""


@dataclass
class VerifyOutcome:
    scraped: ScrapedPrice
    used_for_engine: bool
    price_id: int | None
    menus_recalculated: int
    message: str


def daftar_bahan_engine(db: Session) -> list[Ingredient]:
    """Bahan yang dipakai snapshot mesin rekomendasi (sama dengan engine_data)."""
    final = list(
        db.scalars(
            select(Ingredient)
            .where(
                Ingredient.dataset_version == "FINAL_5B311",
                Ingredient.is_active.is_(True),
            )
            .order_by(Ingredient.name)
        )
    )
    if final:
        return final
    return list(db.scalars(select(Ingredient).order_by(Ingredient.name)))


def normalize_engine_unit(satuan: str | None) -> str | None:
    """Satuan yang aman dipakai mesin (harga per kg / per liter)."""
    text = re.sub(r"\s+", " ", (satuan or "").strip().lower())
    if text in {"kg", "kilogram"}:
        return "kg"
    if text in {"l", "liter", "litre", "1 l", "1l", "1 liter", "1 litre"}:
        return "liter"
    return None


def _append_history(db: Session, price: Price, *, action: str, changed_by: int) -> None:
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
            action=action,
            changed_by=changed_by,
        )
    )


def _append_verification(
    db: Session,
    price: Price,
    *,
    approved: bool,
    admin_id: int,
    note: str | None,
) -> None:
    db.add(
        PriceVerification(
            price_id=price.id,
            admin_id=admin_id,
            status=(
                PriceVerificationStatus.APPROVED
                if approved
                else PriceVerificationStatus.REJECTED
            ),
            note=note,
        )
    )


def _get_or_create_region(db: Session, wilayah: str) -> Region:
    region = db.query(Region).filter(Region.name == wilayah).one_or_none()
    if region is None:
        region = Region(name=wilayah, province="Jawa Timur")
        db.add(region)
        db.flush()
    return region


def _is_warung_survey(scraped: ScrapedPrice) -> bool:
    return (scraped.source_type or "").upper() == "WARUNG_SURVEY"


def _source_text(scraped: ScrapedPrice) -> str:
    if _is_warung_survey(scraped):
        asal = scraped.source_name or scraped.source or "Survei warung"
        return (
            f"{asal}: {scraped.komoditas}, {scraped.wilayah}, "
            f"{scraped.tanggal.isoformat()}"
        )[:150]
    return (
        f"SISKAPERBAPO Jatim: {scraped.komoditas}, {scraped.wilayah}, "
        f"{scraped.tanggal.isoformat()}"
    )[:150]


def _source_url(scraped: ScrapedPrice) -> str:
    if _is_warung_survey(scraped):
        return (scraped.source_url or "")[:255]
    kode = kode_wilayah(scraped.wilayah)
    if not kode:
        return SOURCE_URL
    return f"{SOURCE_URL}?kabkota={kode}&tanggal={scraped.tanggal.isoformat()}"


def _revoke_linked_price(
    db: Session, scraped: ScrapedPrice, admin: User, note: str | None
) -> bool:
    if not scraped.price_id:
        return False
    price = db.get(Price, scraped.price_id)
    if price is None or price.status != PriceStatus.APPROVED:
        return False
    price.status = PriceStatus.REJECTED
    price.verification_status = "REJECTED"
    _append_history(db, price, action="changed", changed_by=admin.id)
    _append_verification(
        db, price, approved=False, admin_id=admin.id, note=note
    )
    return True


def verify_scraped_price(
    db: Session,
    scraped: ScrapedPrice,
    *,
    status: PriceStatus,
    ingredient_id: int | None,
    note: str | None,
    admin: User,
    recalculate: bool = True,
) -> VerifyOutcome:
    if status not in {PriceStatus.APPROVED, PriceStatus.REJECTED}:
        raise VerificationError("Verifikasi harus approved atau rejected.")

    now = now_wib()
    note = (note or "").strip() or None

    if status == PriceStatus.REJECTED:
        revoked = _revoke_linked_price(db, scraped, admin, note)
        scraped.status = PriceStatus.REJECTED
        scraped.verification_status = "REJECTED"
        scraped.verified_by = admin.id
        scraped.verified_at = now
        scraped.verification_note = note
        if ingredient_id is not None:
            scraped.ingredient_id = ingredient_id
        db.commit()
        db.refresh(scraped)
        menus = hitung_gizi_semua_menu(db) if revoked else 0
        message = "Data ditolak."
        if revoked:
            message += " Harga terkait dicabut dari rekomendasi menu."
        return VerifyOutcome(
            scraped=scraped,
            used_for_engine=False,
            price_id=scraped.price_id,
            menus_recalculated=menus,
            message=message,
        )

    if scraped.harga is None or float(scraped.harga) <= 0:
        raise VerificationError("Harga kosong atau 0 tidak dapat diverifikasi.")

    ingredient: Ingredient | None = None
    if ingredient_id is not None:
        ingredient = db.get(Ingredient, ingredient_id)
        if ingredient is None:
            raise VerificationError("Bahan menu tidak ditemukan.")
        if ingredient.id not in {i.id for i in daftar_bahan_engine(db)}:
            raise VerificationError("Bahan tidak aktif di mesin rekomendasi.")

    scraped.status = PriceStatus.APPROVED
    scraped.ingredient_id = ingredient.id if ingredient else None
    scraped.verified_by = admin.id
    scraped.verified_at = now
    scraped.verification_note = note
    scraped.verification_status = "REVIEWED"
    scraped.source_name = scraped.source_name or scraped.source
    scraped.source_type = scraped.source_type or "OFFICIAL_PORTAL_SCRAPER"
    scraped.source_date = scraped.source_date or scraped.tanggal
    scraped.collected_at = scraped.collected_at or scraped.created_at or now
    scraped.location = scraped.location or scraped.wilayah
    scraped.expires_at = scraped.expires_at or (scraped.tanggal + timedelta(days=90))
    norm = normalize_ingredient_price(scraped.harga, scraped.satuan)
    scraped.original_price = norm["original_price"]
    scraped.original_unit = norm["original_unit"]
    scraped.normalized_price = norm["normalized_price"]
    scraped.normalized_unit = norm["normalized_unit"]
    scraped.normalization_note = norm["note"]

    unit = (
        norm["normalized_unit"]
        if norm["normalized_unit"] in {"kg", "liter"}
        else None
    )
    if ingredient is None or unit is None:
        revoked = _revoke_linked_price(db, scraped, admin, note)
        scraped.price_id = None if revoked else scraped.price_id
        db.commit()
        db.refresh(scraped)
        menus = hitung_gizi_semua_menu(db) if revoked else 0
        reason = (
            "Belum dipetakan ke bahan menu"
            if ingredient is None
            else f"Satuan '{scraped.satuan}' belum didukung mesin (hanya kg/liter)"
        )
        return VerifyOutcome(
            scraped=scraped,
            used_for_engine=False,
            price_id=scraped.price_id,
            menus_recalculated=menus,
            message=(
                f"Disetujui sebagai data pasar. {reason}, sehingga belum dipakai "
                "untuk update rekomendasi menu."
            ),
        )

    region = _get_or_create_region(db, scraped.wilayah)
    source_text = _source_text(scraped)
    price_source = (
        PriceSourceType.LAPANGAN
        if (scraped.source_type or "").upper() == "WARUNG_SURVEY"
        else PriceSourceType.SCRAPER
    )
    price = db.get(Price, scraped.price_id) if scraped.price_id else None
    if price is None:
        price = (
            db.query(Price)
            .filter(
                Price.ingredient_id == ingredient.id,
                Price.region_id == region.id,
                Price.recorded_date == scraped.tanggal,
                Price.source_type == price_source,
                Price.source == source_text,
            )
            .order_by(Price.id.desc())
            .first()
        )
    created = price is None
    if created:
        price = Price(
            ingredient_id=ingredient.id,
            region_id=region.id,
            price=norm["normalized_price"],
            unit=unit,
            recorded_date=scraped.tanggal,
            source_type=price_source,
            source=source_text,
            status=PriceStatus.APPROVED,
            source_url=_source_url(scraped),
            wilayah_administratif=scraped.wilayah,
            wilayah_operasional="MADIUN_LOCAL",
            data_status="reviewed",
            dataset_version=ingredient.dataset_version or "LEGACY",
            source_name=scraped.source_name,
            source_date=scraped.tanggal,
            collected_at=now,
            original_price=norm["original_price"],
            original_unit=norm["original_unit"],
            normalized_price=norm["normalized_price"],
            normalized_unit=norm["normalized_unit"],
            normalization_note=norm["note"],
            location=scraped.wilayah,
            verification_status="REVIEWED",
            expires_at=scraped.tanggal + timedelta(days=90),
            is_active=True,
            created_by=admin.id,
        )
        db.add(price)
        db.flush()
        _append_history(db, price, action="new", changed_by=admin.id)
    else:
        price.ingredient_id = ingredient.id
        price.region_id = region.id
        price.price = norm["normalized_price"]
        price.unit = unit
        price.recorded_date = scraped.tanggal
        price.source_type = price_source
        price.source = source_text
        price.source_url = _source_url(scraped)
        price.status = PriceStatus.APPROVED
        price.wilayah_administratif = scraped.wilayah
        price.wilayah_operasional = "MADIUN_LOCAL"
        price.data_status = "reviewed"
        price.dataset_version = ingredient.dataset_version or "LEGACY"
        price.source_name = scraped.source_name
        price.source_date = scraped.tanggal
        price.collected_at = price.collected_at or now
        price.original_price = norm["original_price"]
        price.original_unit = norm["original_unit"]
        price.normalized_price = norm["normalized_price"]
        price.normalized_unit = norm["normalized_unit"]
        price.normalization_note = norm["note"]
        price.location = scraped.wilayah
        price.verification_status = "REVIEWED"
        price.expires_at = scraped.tanggal + timedelta(days=90)
        price.is_active = True
        _append_history(db, price, action="changed", changed_by=admin.id)
    _append_verification(
        db, price, approved=True, admin_id=admin.id, note=note
    )

    scraped.price_id = price.id
    db.commit()
    db.refresh(scraped)
    db.refresh(price)
    menus = hitung_gizi_semua_menu(db) if recalculate else 0
    return VerifyOutcome(
        scraped=scraped,
        used_for_engine=True,
        price_id=price.id,
        menus_recalculated=menus,
        message=(
            f"Disetujui dan dipakai untuk update rekomendasi menu "
            f"({menus} menu dihitung ulang)."
            if recalculate
            else "Disetujui."
        ),
    )
