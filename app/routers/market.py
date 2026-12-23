"""Router harga pangan & monitoring scraper (khusus admin) — FR-23, FR-31.

Semua data disimpan di tabel `prices`, `price_verifications`, `price_history`
(append-only), dan `scraper_runs`. Tidak ada data tiruan di memori.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_roles
from app.db.session import get_db
from app.models.catalog import Ingredient
from app.models.enums import (
    MarketMenuCategory,
    PriceStatus,
    PriceVerificationStatus,
    ScraperStatus,
    VerificationStatus,
)
from app.models.market import (
    MarketMenu,
    MarketPriceObservation,
    MarketPriceStatusHistory,
    MarketVendor,
)
from app.models.price import (
    Price,
    PriceHistory,
    PriceVerification,
    ScrapedPrice,
    ScraperRun,
)
from app.models.recipe import Recipe
from app.models.user import User, UserRole
from app.schemas.market import (
    AdminStatsOut,
    EngineIngredientOut,
    MarketMenuCreate,
    MarketMenuOut,
    MarketMenuUpdate,
    MarketObservationCreate,
    MarketObservationOut,
    MarketObservationUpdate,
    MarketStatusHistoryOut,
    MarketVendorCreate,
    MarketVendorOut,
    MarketVendorUpdate,
    PriceHistoryOut,
    PriceCreate,
    PriceOut,
    PriceUpdate,
    PriceVerifyRequest,
    ScrapedPriceEditRequest,
    ScrapedPriceListOut,
    ScrapedPriceOut,
    ScrapedPriceVerifyOut,
    ScrapedPriceVerifyRequest,
    ScrapeRefreshOut,
    ScraperRunCreate,
    ScraperRunOut,
)
from app.services.price_normalization import (
    normalize_ingredient_price,
    normalize_ready_to_eat_price,
)
from app.services.siskaperbapo import (
    SOURCE_NAME as SCRAPER_SOURCE,
    WILAYAH as SCRAPER_REGIONS,
    ScrapeBusyError,
    run_scrape,
)
from app.services.scraped_price_verification import (
    VerificationError,
    daftar_bahan_engine,
    normalize_engine_unit,
    verify_scraped_price,
)
from app.core.config import settings

router = APIRouter(prefix="/admin", tags=["admin-market"])

AdminDep = Depends(require_roles(UserRole.ADMIN))


def _get_or_404(db: Session, model, obj_id: int, label: str):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} tidak ditemukan."
        )
    return obj


def _effective_status(stored: str | None, expires_at: date | None) -> str | None:
    """Status efektif: harga REVIEWED/VERIFIED yang lewat 90 hari jadi EXPIRED."""
    if stored in {VerificationStatus.REVIEWED.value, VerificationStatus.VERIFIED.value}:
        if expires_at is not None and expires_at < date.today():
            return VerificationStatus.EXPIRED.value
    return stored


def _date_plus_90(source_date: date | None) -> date | None:
    return source_date + timedelta(days=90) if source_date else None


def _validate_source_date(source_date: date | None) -> None:
    if source_date is not None and source_date > date.today():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Tanggal sumber tidak boleh di masa depan.",
        )


def _apply_ingredient_normalization(
    price: Price,
    original_price,
    original_unit: str | None,
    package_size=None,
    package_unit: str | None = None,
) -> None:
    """Hitung ulang dari harga ASLI (bukan dari normalized_price)."""
    try:
        norm = normalize_ingredient_price(
            original_price, original_unit, package_size, package_unit
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    price.original_price = norm["original_price"]
    price.original_unit = norm["original_unit"]
    price.normalized_price = norm["normalized_price"]
    price.normalized_unit = norm["normalized_unit"]
    price.normalization_note = norm["note"]
    if norm["normalized_price"] is not None:
        price.price = norm["normalized_price"]
        price.unit = norm["normalized_unit"]
    else:
        # Simpan harga asli agar tetap dapat diperiksa; baris ini tidak boleh
        # di-approve untuk mesin sebelum ada berat/isi yang diketahui.
        price.price = norm["original_price"]
        price.unit = (norm["original_unit"] or "tidak diketahui")[:20]


def _require_normalized_for_approved(price: Price, next_status: PriceStatus) -> None:
    if next_status != PriceStatus.APPROVED:
        return
    if getattr(price, "normalized_price", None) is None or getattr(
        price, "normalized_unit", None
    ) not in {"kg", "liter"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Harga belum dapat disetujui untuk mesin: satuan belum "
                "terkonversi ke kg/liter."
            ),
        )


def _to_out(price: Price, ingredient_name: str = "") -> PriceOut:
    return PriceOut(
        id=price.id,
        ingredient_id=price.ingredient_id,
        ingredient_name=ingredient_name,
        region_id=price.region_id,
        price=float(price.price),
        unit=price.unit,
        recorded_date=price.recorded_date,
        source_type=price.source_type,
        source=price.source,
        status=price.status,
        source_url=price.source_url,
        wilayah_administratif=price.wilayah_administratif,
        wilayah_operasional=price.wilayah_operasional,
        basis_harga=price.basis_harga,
        eligibility_harga=price.eligibility_harga,
        data_status=price.data_status,
        price_basis=price.price_basis,
        dataset_version=price.dataset_version,
        source_name=price.source_name,
        source_date=price.source_date,
        collected_at=price.collected_at,
        original_price=(
            float(price.original_price) if price.original_price is not None else None
        ),
        original_unit=price.original_unit,
        normalized_price=(
            float(price.normalized_price) if price.normalized_price is not None else None
        ),
        normalized_unit=price.normalized_unit,
        location=price.location,
        verification_status=price.verification_status,
        expires_at=price.expires_at,
        normalization_note=price.normalization_note,
        is_active=bool(price.is_active),
        effective_status=_effective_status(
            price.verification_status, price.expires_at
        ),
        created_at=price.created_at,
    )


def _append_history(
    db: Session,
    price: Price,
    *,
    action: str,
    changed_by: int | None,
) -> None:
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


# --------------------------------------------------------------------------
# Harga
# --------------------------------------------------------------------------
@router.get("/prices", response_model=list[PriceOut], dependencies=[AdminDep])
def list_prices(db: Session = Depends(get_db)) -> list[PriceOut]:
    rows = (
        db.query(Price, Ingredient.name)
        .join(Ingredient, Ingredient.id == Price.ingredient_id, isouter=True)
        .order_by(Price.recorded_date.desc(), Price.id.desc())
        .all()
    )
    return [_to_out(price, name or "-") for price, name in rows]


@router.post(
    "/prices",
    response_model=PriceOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminDep],
)
def create_price(
    payload: PriceCreate,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> PriceOut:
    ingredient = _get_or_404(db, Ingredient, payload.ingredient_id, "Bahan")
    _validate_source_date(payload.source_date)
    orig_price = (
        payload.original_price if payload.original_price is not None else payload.price
    )
    orig_unit = payload.original_unit or payload.unit
    verification = payload.verification_status or (
        VerificationStatus.REVIEWED
        if payload.status == PriceStatus.APPROVED
        else VerificationStatus.UNVERIFIED
    )
    if payload.status == PriceStatus.APPROVED and payload.verification_status is None:
        verification = VerificationStatus.REVIEWED
    source_date = payload.source_date
    price = Price(
        ingredient_id=ingredient.id,
        region_id=payload.region_id,
        recorded_date=payload.recorded_date or source_date or date.today(),
        source_type=payload.source_type,
        source=payload.source,
        status=payload.status,
        source_name=payload.source_name or payload.source,
        source_url=payload.source_url,
        source_date=source_date,
        collected_at=payload.collected_at or datetime.now(),
        location=payload.location,
        verification_status=verification.value,
        expires_at=payload.expires_at or _date_plus_90(source_date),
        is_active=payload.is_active,
        dataset_version="5B323",
        created_by=admin.id,
    )
    _apply_ingredient_normalization(price, orig_price, orig_unit)
    if payload.normalization_note:
        price.normalization_note = payload.normalization_note
    _require_normalized_for_approved(price, payload.status)
    db.add(price)
    db.flush()
    _append_history(db, price, action="new", changed_by=admin.id)
    db.commit()
    db.refresh(price)
    return _to_out(price, ingredient.name)


@router.patch("/prices/{price_id}", response_model=PriceOut, dependencies=[AdminDep])
def update_price(
    price_id: int,
    payload: PriceUpdate,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> PriceOut:
    price = _get_or_404(db, Price, price_id, "Data harga")
    old_status = price.status
    old_price_value = float(price.price)
    old_unit = price.unit
    data = payload.model_dump(exclude_unset=True)
    if "source_date" in data:
        _validate_source_date(data["source_date"])
    changed_status = "status" in data and data["status"] != price.status
    old_verification = price.verification_status
    new_verification = data.pop("verification_status", None)

    renormalize = (
        any(key in data for key in ("original_price", "original_unit"))
        or (
            "price" in data
            and abs(float(data["price"]) - float(price.price)) > 1e-9
        )
        or ("unit" in data and data["unit"] != price.unit)
    )
    if renormalize:
        new_orig_price = data.get(
            "original_price",
            data.get("price", price.original_price or price.price),
        )
        new_orig_unit = data.get(
            "original_unit",
            data.get("unit", price.original_unit or price.unit),
        )
        for key in ("price", "unit", "original_price", "original_unit"):
            data.pop(key, None)
        _apply_ingredient_normalization(price, new_orig_price, new_orig_unit)
    else:
        # Nilai yang sama dari form edit tidak boleh memicu konversi ulang.
        for key in ("price", "unit", "original_price", "original_unit"):
            data.pop(key, None)
    if "source_date" in data:
        price.expires_at = _date_plus_90(data["source_date"])
    for key, value in data.items():
        setattr(price, key, value)
    if new_verification is not None:
        price.verification_status = (
            new_verification.value
            if hasattr(new_verification, "value")
            else str(new_verification)
        )
    if price.status == PriceStatus.APPROVED:
        _require_normalized_for_approved(price, price.status)

    history_actions: list[str] = []
    if changed_status:
        history_actions.append("changed")
    if new_verification is not None and price.verification_status != old_verification:
        history_actions.append(f"verification:{price.verification_status}")
    if data.get("is_active") is False:
        history_actions.append("deactivated")
    elif data.get("is_active") is True:
        history_actions.append("activated")
    if not history_actions and data:
        history_actions.append("changed")
    for action in history_actions:
        _append_history(db, price, action=action[:30], changed_by=admin.id)
    material_changed = (
        abs(float(price.price) - old_price_value) > 1e-9
        or price.unit != old_unit
        or price.status != old_status
    )
    must_recalc = material_changed and (
        old_status == PriceStatus.APPROVED or price.status == PriceStatus.APPROVED
    )
    db.commit()
    if must_recalc:
        # Perubahan harga approved harus tercermin pada biaya resep menurut
        # mekanisme aktual aplikasi (hitung_gizi_semua_menu).
        from app.services.engine_data import hitung_gizi_semua_menu

        hitung_gizi_semua_menu(db)
    db.refresh(price)
    name = db.get(Ingredient, price.ingredient_id)
    return _to_out(price, name.name if name else "-")


@router.get(
    "/prices/{price_id}/history",
    response_model=list[PriceHistoryOut],
    dependencies=[AdminDep],
)
def list_price_history(
    price_id: int, db: Session = Depends(get_db)
) -> list[PriceHistory]:
    _get_or_404(db, Price, price_id, "Data harga")
    return (
        db.query(PriceHistory)
        .filter(PriceHistory.price_id == price_id)
        .order_by(PriceHistory.id)
        .all()
    )


@router.post(
    "/prices/{price_id}/verify",
    response_model=PriceOut,
    dependencies=[AdminDep],
)
def verify_price(
    price_id: int,
    payload: PriceVerifyRequest,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> PriceOut:
    """FR-23: admin menyetujui/menolak data harga sebelum dipakai engine.

    Menyetujui harga mengubah biaya turunan (`recipes.estimated_cost` dan
    `recipe_nutrition`), jadi gizi menu dihitung ulang di sini. Tanpa ini kartu
    katalog menampilkan estimasi lama meski rekomendasi sudah memakai harga
    baru (temuan pengujian A3).
    """
    price = _get_or_404(db, Price, price_id, "Data harga")
    if payload.status == PriceStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Verifikasi harus berstatus approved atau rejected.",
        )
    if price.normalized_price is None or price.normalized_unit is None:
        # Baris lama/field yang belum punya nilai normalisasi dihitung sekali
        # dari harga asli; tidak pernah dari normalized_price.
        _apply_ingredient_normalization(
            price,
            price.original_price if price.original_price is not None else price.price,
            price.original_unit or price.unit,
        )
    if payload.status == PriceStatus.APPROVED:
        _require_normalized_for_approved(price, payload.status)
    status_lama = price.status
    price.status = payload.status
    if payload.verification_status is not None:
        price.verification_status = payload.verification_status.value
    elif payload.status == PriceStatus.APPROVED:
        # Admin menyetujui -> REVIEWED; VERIFIED hanya bila diminta eksplisit.
        price.verification_status = VerificationStatus.REVIEWED.value
    else:
        price.verification_status = VerificationStatus.REJECTED.value
    db.add(
        PriceVerification(
            price_id=price.id,
            admin_id=admin.id,
            status=(
                PriceVerificationStatus.APPROVED
                if payload.status == PriceStatus.APPROVED
                else PriceVerificationStatus.REJECTED
            ),
            note=payload.note,
        )
    )
    db.flush()
    _append_history(db, price, action="changed", changed_by=admin.id)
    db.commit()
    if payload.status == PriceStatus.APPROVED and status_lama != PriceStatus.APPROVED:
        # Hanya saat status berubah menjadi approved: itulah satu-satunya
        # momen harga mulai dipakai engine. Reject tidak perlu hitung ulang.
        from app.services.engine_data import hitung_gizi_semua_menu
        hitung_gizi_semua_menu(db)
    db.refresh(price)
    name = db.get(Ingredient, price.ingredient_id)
    return _to_out(price, name.name if name else "-")


@router.delete(
    "/prices/{price_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AdminDep],
)
def delete_price(
    price_id: int,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> None:
    """Nonaktifkan harga; baris & riwayat tidak dihapus (soft delete)."""
    price = _get_or_404(db, Price, price_id, "Data harga")
    if price.is_active or price.status != PriceStatus.REJECTED:
        old_status = price.status
        price.is_active = False
        # Status engine ikut nonaktif agar formula yang ada (yang membaca
        # status approved) tidak perlu diubah.
        price.status = PriceStatus.REJECTED
        _append_history(db, price, action="deactivated", changed_by=admin.id)
        db.commit()
        if price.status != old_status and old_status == PriceStatus.APPROVED:
            from app.services.engine_data import hitung_gizi_semua_menu

            hitung_gizi_semua_menu(db)


# --------------------------------------------------------------------------
# Harga pasar SISKAPERBAPO (hasil scraping)
# --------------------------------------------------------------------------
def _last_scrape_update(db: Session) -> datetime | None:
    run = (
        db.query(ScraperRun)
        .filter(
            ScraperRun.source == SCRAPER_SOURCE,
            ScraperRun.status.in_([ScraperStatus.SUCCESS, ScraperStatus.PARTIAL]),
            ScraperRun.finished_at.isnot(None),
        )
        .order_by(ScraperRun.finished_at.desc(), ScraperRun.id.desc())
        .first()
    )
    return run.finished_at if run else None


def _scraped_price_out(
    row: ScrapedPrice,
    ingredient_names: dict[int, str],
    user_names: dict[int, str],
) -> ScrapedPriceOut:
    return ScrapedPriceOut(
        id=row.id,
        tanggal=row.tanggal,
        wilayah=row.wilayah,
        komoditas=row.komoditas,
        satuan=row.satuan,
        harga=float(row.harga),
        source=row.source,
        source_url=row.source_url,
        status=row.status,
        ingredient_id=row.ingredient_id,
        ingredient_name=(
            ingredient_names.get(row.ingredient_id) if row.ingredient_id else None
        ),
        verified_by=row.verified_by,
        verified_by_name=(user_names.get(row.verified_by) if row.verified_by else None),
        verified_at=row.verified_at,
        verification_note=row.verification_note,
        price_id=row.price_id,
        engine_unit=(
            row.normalized_unit or normalize_engine_unit(row.satuan)
        ),
        used_for_engine=bool(
            row.price_id is not None and row.status == PriceStatus.APPROVED
        ),
        source_name=row.source_name or row.source,
        source_type=row.source_type,
        source_date=row.source_date or row.tanggal,
        collected_at=row.collected_at or row.created_at,
        original_price=(
            float(row.original_price)
            if row.original_price is not None
            else float(row.harga)
        ),
        original_unit=row.original_unit or row.satuan,
        normalized_price=(
            float(row.normalized_price) if row.normalized_price is not None else None
        ),
        normalized_unit=row.normalized_unit,
        location=row.location or row.wilayah,
        verification_status=row.verification_status,
        expires_at=row.expires_at,
        normalization_note=row.normalization_note,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get(
    "/scraped-prices",
    response_model=ScrapedPriceListOut,
    dependencies=[AdminDep],
)
def list_scraped_prices(db: Session = Depends(get_db)) -> ScrapedPriceListOut:
    rows = (
        db.query(ScrapedPrice)
        .order_by(
            ScrapedPrice.tanggal.desc(),
            ScrapedPrice.wilayah.asc(),
            ScrapedPrice.komoditas.asc(),
        )
        .all()
    )
    ingredients = daftar_bahan_engine(db)
    ingredient_names = {i.id: i.name for i in ingredients}
    user_names = {u.id: u.name for u in db.query(User).all()}
    return ScrapedPriceListOut(
        items=[
            _scraped_price_out(row, ingredient_names, user_names) for row in rows
        ],
        last_updated=_last_scrape_update(db),
        schedule_time=settings.scraper_schedule_time,
        schedule_timezone=settings.scraper_timezone,
        regions=[nama for _, nama in SCRAPER_REGIONS],
        ingredients=[
            EngineIngredientOut(
                id=i.id, code=i.code, name=i.name, unit=i.unit
            )
            for i in ingredients
        ],
    )


@router.post(
    "/scraped-prices/{scraped_price_id}/verify",
    response_model=ScrapedPriceVerifyOut,
    dependencies=[AdminDep],
)
def verify_scraped_price_endpoint(
    scraped_price_id: int,
    payload: ScrapedPriceVerifyRequest,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> ScrapedPriceVerifyOut:
    """Setujui/tolak harga pasar; yang disetujui masuk ke `prices` + mesin."""
    if payload.status == PriceStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Verifikasi harus approved atau rejected.",
        )
    scraped = _get_or_404(db, ScrapedPrice, scraped_price_id, "Data harga pasar")
    if "ingredient_id" in payload.model_fields_set:
        ingredient_id = payload.ingredient_id
    else:
        ingredient_id = scraped.ingredient_id
    try:
        outcome = verify_scraped_price(
            db,
            scraped,
            status=payload.status,
            ingredient_id=ingredient_id,
            note=payload.note,
            admin=admin,
        )
    except VerificationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    ingredient_names = {i.id: i.name for i in daftar_bahan_engine(db)}
    user_names = {u.id: u.name for u in db.query(User).all()}
    return ScrapedPriceVerifyOut(
        item=_scraped_price_out(outcome.scraped, ingredient_names, user_names),
        used_for_engine=outcome.used_for_engine,
        price_id=outcome.price_id,
        menus_recalculated=outcome.menus_recalculated,
        message=outcome.message,
    )


@router.patch(
    "/scraped-prices/{scraped_price_id}",
    response_model=ScrapedPriceOut,
    dependencies=[AdminDep],
)
def edit_scraped_price(
    scraped_price_id: int,
    payload: ScrapedPriceEditRequest,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> ScrapedPriceOut:
    """Perbaiki harga/satuan/pemetaan baris pasar yang belum approved.

    Dipakai admin untuk memperbaiki data yang gagal dinormalisasi. Baris yang
    sudah approved harus ditolak lebih dulu agar mesin tidak memakai harga
    setengah berubah; riwayat harga lama tetap tersimpan.
    """
    scraped = _get_or_404(db, ScrapedPrice, scraped_price_id, "Data harga pasar")
    if scraped.status == PriceStatus.APPROVED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tolak dulu harga pasar yang sudah disetujui sebelum mengubahnya.",
        )
    data = payload.model_dump(exclude_unset=True)
    if payload.ingredient_id is not None:
        _get_or_404(db, Ingredient, payload.ingredient_id, "Bahan")
    new_harga = (
        Decimal(str(payload.harga)) if payload.harga is not None else scraped.harga
    )
    new_satuan = payload.satuan if payload.satuan is not None else scraped.satuan
    try:
        norm = normalize_ingredient_price(new_harga, new_satuan)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    scraped.harga = norm["original_price"]
    scraped.satuan = new_satuan
    if "ingredient_id" in data:
        scraped.ingredient_id = payload.ingredient_id
    scraped.source_name = scraped.source_name or scraped.source
    scraped.source_type = scraped.source_type or "OFFICIAL_PORTAL_SCRAPER"
    scraped.source_date = scraped.source_date or scraped.tanggal
    scraped.collected_at = scraped.collected_at or scraped.created_at or datetime.now()
    scraped.location = scraped.location or scraped.wilayah
    scraped.expires_at = scraped.tanggal + timedelta(days=90)
    scraped.original_price = norm["original_price"]
    scraped.original_unit = norm["original_unit"]
    scraped.normalized_price = norm["normalized_price"]
    scraped.normalized_unit = norm["normalized_unit"]
    scraped.normalization_note = norm["note"]
    if scraped.status != PriceStatus.PENDING:
        scraped.status = PriceStatus.PENDING
        scraped.verified_by = None
        scraped.verified_at = None
        scraped.price_id = None
    scraped.verification_status = "UNVERIFIED"
    if payload.note:
        scraped.verification_note = payload.note[:255]
    db.commit()
    db.refresh(scraped)
    ingredient_names = {i.id: i.name for i in daftar_bahan_engine(db)}
    user_names = {u.id: u.name for u in db.query(User).all()}
    return _scraped_price_out(scraped, ingredient_names, user_names)


@router.post(
    "/scraped-prices/refresh",
    response_model=ScrapeRefreshOut,
    dependencies=[AdminDep],
)
def refresh_scraped_prices(db: Session = Depends(get_db)) -> ScrapeRefreshOut:
    """Tombol "Ambil Sekarang": scraping hari ini (WIB) untuk kedua wilayah."""
    try:
        outcome = run_scrape(db)
    except ScrapeBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return ScrapeRefreshOut(
        run_id=outcome.run_id,
        status=outcome.status,
        tanggal=outcome.tanggal,
        items_count=outcome.items_count,
        inserted=outcome.inserted,
        updated=outcome.updated,
        unchanged=outcome.unchanged,
        per_region=outcome.per_region,
        errors=outcome.errors,
        started_at=outcome.started_at,
        finished_at=outcome.finished_at,
        last_updated=_last_scrape_update(db),
    )


# --------------------------------------------------------------------------
# Harga makanan siap santap (domain terpisah, DISPLAY_ONLY)
# --------------------------------------------------------------------------
def _vendor_out(v: MarketVendor) -> MarketVendorOut:
    return MarketVendorOut.model_validate(v)


def _menu_out(menu: MarketMenu, vendor: MarketVendor | None) -> MarketMenuOut:
    return MarketMenuOut(
        id=menu.id,
        vendor_id=menu.vendor_id,
        vendor_name=vendor.vendor_name if vendor else "",
        vendor_type=vendor.vendor_type if vendor else "",
        kabupaten_kota=vendor.kabupaten_kota if vendor else None,
        vendor_menu_name=menu.vendor_menu_name,
        standardized_menu_name=menu.standardized_menu_name,
        menu_category=menu.menu_category,
        menu_form=menu.menu_form,
        serving_description=menu.serving_description,
        portion_weight_g=(
            float(menu.portion_weight_g) if menu.portion_weight_g is not None else None
        ),
        availability_status=menu.availability_status,
        source_name=menu.source_name,
        source_url=menu.source_url,
        source_type=menu.source_type,
        source_date=menu.source_date,
        collected_at=menu.collected_at,
        verification_status=menu.verification_status,
        is_active=bool(menu.is_active),
        notes=menu.notes,
        created_at=menu.created_at,
        updated_at=menu.updated_at,
    )


def _observation_out(
    obs: MarketPriceObservation, menu: MarketMenu | None, vendor: MarketVendor | None
) -> MarketObservationOut:
    return MarketObservationOut(
        id=obs.id,
        market_menu_id=obs.market_menu_id,
        vendor_id=vendor.id if vendor else None,
        vendor_name=vendor.vendor_name if vendor else "",
        vendor_type=vendor.vendor_type if vendor else "",
        vendor_menu_name=menu.vendor_menu_name if menu else "",
        standardized_menu_name=menu.standardized_menu_name if menu else None,
        menu_category=menu.menu_category if menu else "",
        menu_form=menu.menu_form if menu else "",
        serving_description=menu.serving_description if menu else None,
        observed_price_idr=obs.observed_price_idr,
        original_price=float(obs.original_price),
        original_unit=obs.original_unit,
        normalized_price=(
            float(obs.normalized_price) if obs.normalized_price is not None else None
        ),
        normalized_unit=obs.normalized_unit,
        normalization_note=obs.normalization_note,
        location=obs.location,
        source_name=obs.source_name,
        source_url=obs.source_url,
        source_type=obs.source_type,
        source_date=obs.source_date,
        collected_at=obs.collected_at,
        verification_status=obs.verification_status,
        effective_status=_effective_status(obs.verification_status, obs.expires_at),
        expires_at=obs.expires_at,
        notes=obs.notes,
        created_at=obs.created_at,
        updated_at=obs.updated_at,
    )


def _append_market_status(
    db: Session,
    obs: MarketPriceObservation,
    *,
    from_status: str | None,
    to_status: str,
    reason: str,
    changed_by: int | None,
) -> None:
    db.add(
        MarketPriceStatusHistory(
            observation_id=obs.id,
            from_status=from_status,
            to_status=to_status,
            reason=reason[:255],
            changed_by=changed_by,
        )
    )


def _normalize_rte_or_422(price: int, unit: str):
    try:
        return normalize_ready_to_eat_price(price, unit)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


def _reject_not_available_status(value: VerificationStatus | str | None) -> str | None:
    text = value.value if hasattr(value, "value") else value
    if text == VerificationStatus.NOT_AVAILABLE.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Status NOT_AVAILABLE adalah status ketersediaan menu, bukan "
                "status baris observasi harga."
            ),
        )
    return text


@router.get(
    "/market-vendors", response_model=list[MarketVendorOut], dependencies=[AdminDep]
)
def list_market_vendors(db: Session = Depends(get_db)) -> list[MarketVendorOut]:
    rows = db.query(MarketVendor).order_by(MarketVendor.vendor_name).all()
    return [_vendor_out(v) for v in rows]


@router.post(
    "/market-vendors",
    response_model=MarketVendorOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminDep],
)
def create_market_vendor(
    payload: MarketVendorCreate,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> MarketVendorOut:
    _validate_source_date(payload.source_date)
    existing = (
        db.query(MarketVendor)
        .filter(
            MarketVendor.vendor_name == payload.vendor_name,
            MarketVendor.location == payload.location,
            MarketVendor.address == payload.address,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Penyedia dengan nama & lokasi yang sama sudah ada.",
        )
    vendor = MarketVendor(
        **payload.model_dump(exclude={"verification_status"}),
        verification_status=payload.verification_status.value,
        collected_at=datetime.now(),
        created_by=admin.id,
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    return _vendor_out(vendor)


@router.patch(
    "/market-vendors/{vendor_id}",
    response_model=MarketVendorOut,
    dependencies=[AdminDep],
)
def update_market_vendor(
    vendor_id: int,
    payload: MarketVendorUpdate,
    db: Session = Depends(get_db),
    _: User = AdminDep,
) -> MarketVendorOut:
    vendor = _get_or_404(db, MarketVendor, vendor_id, "Penyedia")
    data = payload.model_dump(exclude_unset=True)
    if "source_date" in data:
        _validate_source_date(data["source_date"])
    if "verification_status" in data and data["verification_status"] is not None:
        v = data["verification_status"]
        data["verification_status"] = v.value if hasattr(v, "value") else v
    for key, value in data.items():
        setattr(vendor, key, value)
    db.commit()
    db.refresh(vendor)
    return _vendor_out(vendor)


@router.delete(
    "/market-vendors/{vendor_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AdminDep],
)
def deactivate_market_vendor(
    vendor_id: int, db: Session = Depends(get_db)
) -> None:
    """Nonaktifkan penyedia (tidak ada hard delete)."""
    vendor = _get_or_404(db, MarketVendor, vendor_id, "Penyedia")
    vendor.is_active = False
    vendor.vendor_status = "REPORTED_CLOSED"
    db.commit()


@router.get(
    "/market-menus", response_model=list[MarketMenuOut], dependencies=[AdminDep]
)
def list_market_menus(db: Session = Depends(get_db)) -> list[MarketMenuOut]:
    rows = (
        db.query(MarketMenu, MarketVendor)
        .join(MarketVendor, MarketVendor.id == MarketMenu.vendor_id, isouter=True)
        .order_by(MarketMenu.vendor_id, MarketMenu.vendor_menu_name)
        .all()
    )
    return [_menu_out(menu, vendor) for menu, vendor in rows]


@router.post(
    "/market-menus",
    response_model=MarketMenuOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminDep],
)
def create_market_menu(
    payload: MarketMenuCreate,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> MarketMenuOut:
    vendor = _get_or_404(db, MarketVendor, payload.vendor_id, "Penyedia")
    if vendor.vendor_type != "WARUNG_MAKAN":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Kategori penjual hanya WARUNG_MAKAN.",
        )
    _validate_source_date(payload.source_date)
    duplicate = (
        db.query(MarketMenu)
        .filter(
            MarketMenu.vendor_id == payload.vendor_id,
            MarketMenu.vendor_menu_name == payload.vendor_menu_name,
        )
        .first()
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Menu dengan nama yang sama sudah ada pada warung ini.",
        )
    data = payload.model_dump(exclude={"menu_category", "verification_status"})
    menu = MarketMenu(
        **data,
        menu_category=payload.menu_category.value,
        verification_status=payload.verification_status.value,
        collected_at=datetime.now(),
        created_by=admin.id,
    )
    db.add(menu)
    db.commit()
    db.refresh(menu)
    return _menu_out(menu, vendor)


@router.patch(
    "/market-menus/{menu_id}", response_model=MarketMenuOut, dependencies=[AdminDep]
)
def update_market_menu(
    menu_id: int,
    payload: MarketMenuUpdate,
    db: Session = Depends(get_db),
    _: User = AdminDep,
) -> MarketMenuOut:
    menu = _get_or_404(db, MarketMenu, menu_id, "Menu")
    data = payload.model_dump(exclude_unset=True)
    if "source_date" in data:
        _validate_source_date(data["source_date"])
    if data.get("menu_category") is not None:
        mc = data["menu_category"]
        data["menu_category"] = mc.value if hasattr(mc, "value") else mc
    if data.get("verification_status") is not None:
        vs = data["verification_status"]
        data["verification_status"] = vs.value if hasattr(vs, "value") else vs
    if data.get("vendor_id") is not None:
        vendor = _get_or_404(db, MarketVendor, data["vendor_id"], "Penyedia")
        if vendor.vendor_type != "WARUNG_MAKAN":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Kategori penjual hanya WARUNG_MAKAN.",
            )
    try:
        for key, value in data.items():
            setattr(menu, key, value)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Menu dengan nama yang sama sudah ada pada warung ini.",
        ) from exc
    db.refresh(menu)
    return _menu_out(menu, db.get(MarketVendor, menu.vendor_id))


@router.delete(
    "/market-menus/{menu_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AdminDep],
)
def deactivate_market_menu(menu_id: int, db: Session = Depends(get_db)) -> None:
    menu = _get_or_404(db, MarketMenu, menu_id, "Menu")
    menu.is_active = False
    db.commit()


@router.get(
    "/market-observations",
    response_model=list[MarketObservationOut],
    dependencies=[AdminDep],
)
def list_market_observations(db: Session = Depends(get_db)) -> list[MarketObservationOut]:
    rows = (
        db.query(MarketPriceObservation, MarketMenu, MarketVendor)
        .join(MarketMenu, MarketMenu.id == MarketPriceObservation.market_menu_id, isouter=True)
        .join(MarketVendor, MarketVendor.id == MarketMenu.vendor_id, isouter=True)
        .order_by(
            MarketPriceObservation.source_date.desc(),
            MarketPriceObservation.id.desc(),
        )
        .all()
    )
    return [_observation_out(obs, menu, vendor) for obs, menu, vendor in rows]


@router.post(
    "/market-observations",
    response_model=MarketObservationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminDep],
)
def create_market_observation(
    payload: MarketObservationCreate,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> MarketObservationOut:
    menu = _get_or_404(db, MarketMenu, payload.market_menu_id, "Menu")
    vendor = _get_or_404(db, MarketVendor, menu.vendor_id, "Penyedia")
    if vendor.vendor_type != "WARUNG_MAKAN":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Kategori penjual hanya WARUNG_MAKAN.",
        )
    _validate_source_date(payload.source_date)
    status_value = _reject_not_available_status(payload.verification_status)
    norm = _normalize_rte_or_422(payload.observed_price_idr, payload.original_unit)
    obs = MarketPriceObservation(
        market_menu_id=menu.id,
        observed_price_idr=payload.observed_price_idr,
        original_price=norm["original_price"],
        original_unit=norm["original_unit"],
        normalized_price=norm["normalized_price"],
        normalized_unit=norm["normalized_unit"],
        normalization_note=norm["note"],
        location=payload.location,
        source_name=payload.source_name,
        source_url=payload.source_url,
        source_type=payload.source_type,
        source_date=payload.source_date,
        collected_at=datetime.now(),
        verification_status=status_value or VerificationStatus.UNVERIFIED.value,
        expires_at=_date_plus_90(payload.source_date),
        notes=payload.notes,
        recorded_by=admin.id,
    )
    db.add(obs)
    db.flush()
    _append_market_status(
        db,
        obs,
        from_status=None,
        to_status=obs.verification_status,
        reason="created",
        changed_by=admin.id,
    )
    db.commit()
    db.refresh(obs)
    return _observation_out(obs, menu, vendor)


@router.patch(
    "/market-observations/{observation_id}",
    response_model=MarketObservationOut,
    dependencies=[AdminDep],
)
def update_market_observation(
    observation_id: int,
    payload: MarketObservationUpdate,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> MarketObservationOut:
    obs = _get_or_404(db, MarketPriceObservation, observation_id, "Observasi harga")
    menu = db.get(MarketMenu, obs.market_menu_id)
    vendor = db.get(MarketVendor, menu.vendor_id) if menu else None
    data = payload.model_dump(exclude_unset=True)
    reason = (data.pop("reason", None) or "").strip() or None
    old_status = obs.verification_status
    new_status_raw = data.pop("verification_status", None)
    new_status = _reject_not_available_status(new_status_raw) if new_status_raw is not None else None

    if "source_date" in data:
        _validate_source_date(data["source_date"])
        obs.expires_at = _date_plus_90(data["source_date"])

    price_changed = any(
        k in data for k in ("observed_price_idr", "original_unit")
    )
    for key, value in data.items():
        setattr(obs, key, value)
    if price_changed:
        norm = _normalize_rte_or_422(obs.observed_price_idr, obs.original_unit)
        obs.original_price = norm["original_price"]
        obs.original_unit = norm["original_unit"]
        obs.normalized_price = norm["normalized_price"]
        obs.normalized_unit = norm["normalized_unit"]
        obs.normalization_note = norm["note"]
    if new_status is not None:
        obs.verification_status = new_status

    if obs.verification_status != old_status:
        _append_market_status(
            db,
            obs,
            from_status=old_status,
            to_status=obs.verification_status,
            reason=reason or "admin_update",
            changed_by=admin.id,
        )
    elif price_changed or data:
        _append_market_status(
            db,
            obs,
            from_status=old_status,
            to_status=obs.verification_status,
            reason=reason or "admin_edit",
            changed_by=admin.id,
        )
    db.commit()
    db.refresh(obs)
    return _observation_out(obs, menu, vendor)


@router.delete(
    "/market-observations/{observation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AdminDep],
)
def deactivate_market_observation(
    observation_id: int,
    db: Session = Depends(get_db),
    admin: User = AdminDep,
) -> None:
    """Tolak/nonaktifkan observasi; baris & histori tetap tersimpan."""
    obs = _get_or_404(db, MarketPriceObservation, observation_id, "Observasi harga")
    if obs.verification_status != VerificationStatus.REJECTED.value:
        old = obs.verification_status
        obs.verification_status = VerificationStatus.REJECTED.value
        _append_market_status(
            db,
            obs,
            from_status=old,
            to_status=VerificationStatus.REJECTED.value,
            reason="deactivated_by_admin",
            changed_by=admin.id,
        )
        db.commit()


@router.get(
    "/market-observations/{observation_id}/history",
    response_model=list[MarketStatusHistoryOut],
    dependencies=[AdminDep],
)
def list_market_observation_history(
    observation_id: int, db: Session = Depends(get_db)
) -> list[MarketPriceStatusHistory]:
    _get_or_404(db, MarketPriceObservation, observation_id, "Observasi harga")
    return (
        db.query(MarketPriceStatusHistory)
        .filter(MarketPriceStatusHistory.observation_id == observation_id)
        .order_by(MarketPriceStatusHistory.id)
        .all()
    )


# --------------------------------------------------------------------------
# Log scraper
# --------------------------------------------------------------------------
@router.get("/scraper-runs", response_model=list[ScraperRunOut], dependencies=[AdminDep])
def list_scraper_runs(db: Session = Depends(get_db)) -> list[ScraperRun]:
    return db.query(ScraperRun).order_by(ScraperRun.id.desc()).limit(50).all()


@router.post(
    "/scraper-runs",
    response_model=ScraperRunOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[AdminDep],
)
def create_scraper_run(
    payload: ScraperRunCreate, db: Session = Depends(get_db)
) -> ScraperRun:
    now = datetime.now()
    run = ScraperRun(
        source=payload.source,
        started_at=now,
        finished_at=now,
        status=payload.status,
        items_count=payload.items_count,
        error_message=payload.error_message,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


# --------------------------------------------------------------------------
# Statistik dashboard admin
# --------------------------------------------------------------------------
@router.get("/stats", response_model=AdminStatsOut, dependencies=[AdminDep])
def admin_stats(db: Session = Depends(get_db)) -> AdminStatsOut:
    return AdminStatsOut(
        ingredients=db.query(Ingredient).count(),
        recipes=db.query(Recipe).count(),
        pending_prices=db.query(Price).filter(Price.status == PriceStatus.PENDING).count(),
        approved_prices=db.query(Price).filter(Price.status == PriceStatus.APPROVED).count(),
        users=db.query(User).count(),
        scraper_failures=db.query(ScraperRun).filter(ScraperRun.status == ScraperStatus.FAILED).count(),
    )
