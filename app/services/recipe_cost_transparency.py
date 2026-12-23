"""Transparansi biaya bahan per porsi + harga warung (Stage 5B.3.24).

Modul ini TIDAK mengubah formula biaya resep yang berlaku. Rincian mengikuti
aturan yang sama dengan `engine_data`:
- harga yang dipakai hanya `prices.status='approved'` terbaru per bahan,
- berat bersih dibagi BDD (`bdd_percent`) lalu dikonversi ke kg,
- total resep dibagi `servings` untuk biaya per porsi.

Tambahan pengaman transparansi:
- harga berstatus UNVERIFIED/REJECTED/EXPIRED tidak dipakai sebagai biaya,
- konversi volume (ml/liter) hanya boleh lewat harga per liter atau densitas
  yang tercatat; tidak pernah mengasumsikan 1 ml = 1 gram,
- bahan tanpa harga/konversi ditandai belum dapat dihitung (NULL, bukan 0).

Domain harga siap santap (`market_*`) hanya dibaca untuk tampilan pembanding
DISPLAY_ONLY; tidak pernah masuk perhitungan biaya/SAW/GGL.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.models.catalog import Ingredient, NutritionFact
from app.models.enums import PriceStatus
from app.models.market import MarketMenu, MarketPriceObservation, MarketVendor
from app.models.price import Price
from app.models.recipe import Recipe, RecipeIngredient

Q2 = Decimal("0.01")
Q0 = Decimal("1")
MASS_TO_G = {
    "g": Decimal("1"), "gram": Decimal("1"),
    "kg": Decimal("1000"), "kilogram": Decimal("1000"),
    "ons": Decimal("100"),
}
VOLUME_TO_L = {
    "ml": Decimal("0.001"), "mili": Decimal("0.001"), "milliliter": Decimal("0.001"),
    "liter": Decimal("1"), "litre": Decimal("1"), "l": Decimal("1"), "ltr": Decimal("1"),
}
OIL_RETENTION_NOTE = (
    "Retensi minyak tidak diketahui; biaya minyak dihitung dari jumlah minyak "
    "yang digunakan dalam resep, bukan klaim jumlah minyak yang terserap ke makanan."
)
COST_DISCLAIMER = (
    "Estimasi biaya bahan per porsi, bukan keseluruhan biaya operasional memasak."
)
WARUNG_DISCLAIMER = (
    "Harga di warung berasal dari data pasar/publik yang dapat berubah. Status "
    "UNVERIFIED berarti belum diperiksa admin dan bukan harga terverifikasi."
)


def _dec(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _unit(value: str | None) -> str:
    text = re.sub(r"\s+", " ", (value or "").strip().lower())
    if text == "l":
        return "liter"
    if text in {"kilogram", "kilo"}:
        return "kg"
    if text in {"litre", "ltr"}:
        return "liter"
    return text


def _effective_status(verification_status: str | None, expires_at: date | None, today: date) -> str | None:
    if verification_status in {"REVIEWED", "VERIFIED"} and expires_at is not None and expires_at < today:
        return "EXPIRED"
    return verification_status


def _price_unit(price: Price) -> str:
    return _unit(price.normalized_unit or price.unit)


def _price_value(price: Price) -> Decimal | None:
    raw = price.normalized_price if price.normalized_price is not None else price.price
    return _dec(raw)


def _price_candidate_map(db: Session, ingredient_ids: set[int]) -> dict[int, Price]:
    """Harga terbaru: utamakan approved terbaru (sama seperti engine), fallback terbaru apa pun."""
    if not ingredient_ids:
        return {}
    rows = db.scalars(
        select(Price)
        .where(Price.ingredient_id.in_(ingredient_ids))
        .order_by(Price.recorded_date.desc(), Price.id.desc())
    ).all()
    approved: dict[int, Price] = {}
    latest_any: dict[int, Price] = {}
    for p in rows:
        status = p.status.value if hasattr(p.status, "value") else str(p.status)
        latest_any.setdefault(p.ingredient_id, p)
        if status == PriceStatus.APPROVED.value:
            approved.setdefault(p.ingredient_id, p)
    return {
        iid: approved.get(iid) or latest_any[iid]
        for iid in ingredient_ids
        if iid in approved or iid in latest_any
    }


def _price_meta(price: Price | None, today: date) -> dict:
    if price is None:
        return {
            "price_id": None,
            "usable": False,
            "reason": "Belum ada data harga untuk bahan ini.",
            "price_value": None,
            "price_unit": None,
            "original_price": None,
            "original_unit": None,
            "source_name": None,
            "source": None,
            "source_url": None,
            "source_date": None,
            "recorded_date": None,
            "verification_status": None,
            "effective_status": "NOT_AVAILABLE",
            "status_engine": None,
            "eligibility_harga": None,
            "location": None,
            "normalization_note": None,
        }
    status = price.status.value if hasattr(price.status, "value") else str(price.status)
    ver = price.verification_status
    eff = _effective_status(ver, price.expires_at, today)
    usable = (
        status == PriceStatus.APPROVED.value
        and eff in {"REVIEWED", "VERIFIED"}
    )
    reason = None
    if not usable:
        if status != PriceStatus.APPROVED.value:
            if ver == "UNVERIFIED" or ver is None:
                reason = "Harga belum diverifikasi admin (UNVERIFIED); tidak dipakai untuk biaya."
            else:
                reason = f"Harga berstatus {status}; belum layak untuk perhitungan biaya."
        elif eff == "EXPIRED":
            reason = "Harga kedaluwarsa (EXPIRED); tidak dipakai untuk biaya."
        else:
            reason = f"Status verifikasi harga {ver or 'tidak diketahui'} belum layak untuk biaya."
    return {
        "price_id": price.id,
        "usable": usable,
        "reason": reason,
        "price_value": float(_price_value(price)) if _price_value(price) is not None else None,
        "price_unit": _price_unit(price),
        "original_price": float(price.original_price) if price.original_price is not None else float(price.price),
        "original_unit": price.original_unit or price.unit,
        "source_name": price.source_name or price.source,
        "source": price.source,
        "source_url": price.source_url,
        "source_date": (price.source_date or price.recorded_date).isoformat()
        if (price.source_date or price.recorded_date) else None,
        "recorded_date": price.recorded_date.isoformat() if price.recorded_date else None,
        "verification_status": ver,
        "effective_status": eff or status.upper(),
        "status_engine": status,
        "eligibility_harga": price.eligibility_harga,
        "location": price.location or price.wilayah_administratif,
        "normalization_note": price.normalization_note,
    }


def _hitung_baris(
    ri: RecipeIngredient,
    ing: Ingredient | None,
    nz: NutritionFact | None,
    price: Price | None,
    servings: Decimal,
    today: date,
) -> tuple[dict, Decimal | None]:
    name = (ing.name if ing else None) or ri.name
    quantity = _dec(ri.quantity) or Decimal("0")
    qty_per_portion = quantity / servings if servings else None
    pm = _price_meta(price, today)
    row = {
        "ingredient_id": ri.ingredient_id,
        "name": name,
        "quantity": float(quantity),
        "unit": ri.unit,
        "quantity_per_portion": float(qty_per_portion.quantize(Q2, rounding=ROUND_HALF_UP)) if qty_per_portion is not None else None,
        "bdd_percent": float(nz.bdd_percent) if nz is not None and nz.bdd_percent is not None else None,
        "price_id": pm["price_id"],
        "price_usable": bool(pm["usable"]),
        "price_status": pm["effective_status"],
        "verification_status": pm["verification_status"],
        "price_value": pm["price_value"],
        "price_unit": pm["price_unit"],
        "price_original_value": pm["original_price"],
        "price_original_unit": pm["original_unit"],
        "price_source_name": pm["source_name"],
        "price_source": pm["source"],
        "price_source_url": pm["source_url"],
        "price_source_date": pm["source_date"],
        "price_location": pm["location"],
        "price_eligibility": pm["eligibility_harga"],
        "conversion": None,
        "bdd_applied": False,
        "billed_amount": None,
        "billed_unit": None,
        "cost_per_portion": None,
        "cost_total_recipe": None,
        "cost_status": "BELUM_DIHITUNG",
        "reason": None,
        "oil_retention_note": None,
    }
    if "minyak" in name.lower():
        row["oil_retention_note"] = OIL_RETENTION_NOTE

    if ri.ingredient_id is None or ing is None:
        row["reason"] = "Bahan tidak terhubung ke master bahan."
        return row, None
    if not pm["usable"]:
        row["reason"] = pm["reason"]
        return row, None
    bdd = _dec(nz.bdd_percent) if nz is not None else None
    if bdd is None or bdd <= 0:
        row["reason"] = "BDD bahan belum tersedia; biaya belum dapat dihitung."
        return row, None
    bdd_frac = bdd / Decimal("100")
    price_value = _dec(pm["price_value"])
    p_unit = pm["price_unit"]
    r_unit = _unit(ri.unit)
    if price_value is None or price_value <= 0:
        row["reason"] = "Nilai harga tidak valid."
        return row, None
    density = _dec(ing.density_g_per_ml) if getattr(ing, "density_g_per_ml", None) is not None else None

    cost_recipe: Decimal | None = None
    billed_amount: Decimal | None = None
    billed_unit: str | None = None
    conversion: str | None = None

    if r_unit in MASS_TO_G:
        grams = quantity * MASS_TO_G[r_unit]
        if p_unit == "kg":
            billed_grams = grams / bdd_frac
            billed_amount = billed_grams / Decimal("1000")
            billed_unit = "kg"
            cost_recipe = billed_amount * price_value
            conversion = (
                f"{quantity} {ri.unit} → {grams} g; BDD {bdd}% → "
                f"{billed_grams.quantize(Q2, rounding=ROUND_HALF_UP)} g kotor = "
                f"{billed_amount.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)} kg"
            )
        elif p_unit == "liter":
            if density is None or density <= 0:
                row["reason"] = "Harga per liter membutuhkan densitas bahan; tidak diasumsikan 1 ml = 1 g."
                return row, None
            billed_grams = grams / bdd_frac
            liters = billed_grams / density / Decimal("1000")
            billed_amount = liters
            billed_unit = "liter"
            cost_recipe = liters * price_value
            conversion = (
                f"{quantity} {ri.unit} → {grams} g; BDD {bdd}% → ÷ densitas "
                f"{density} g/ml = {liters.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)} liter"
            )
        else:
            row["reason"] = f"Satuan harga '{p_unit}' tidak didukung untuk satuan resep '{ri.unit}'."
            return row, None
    elif r_unit in VOLUME_TO_L:
        liters = quantity * VOLUME_TO_L[r_unit]
        if p_unit == "liter":
            billed_liters = liters / bdd_frac
            billed_amount = billed_liters
            billed_unit = "liter"
            cost_recipe = billed_liters * price_value
            conversion = (
                f"{quantity} {ri.unit} → {liters.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)} liter; "
                f"BDD {bdd}% → {billed_liters.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)} liter"
            )
        elif p_unit == "kg":
            if density is None or density <= 0:
                row["reason"] = (
                    "Konversi ml ke gram membutuhkan densitas bahan; tidak diasumsikan 1 ml = 1 g."
                )
                return row, None
            billed_grams = liters * Decimal("1000") * density / bdd_frac
            billed_amount = billed_grams / Decimal("1000")
            billed_unit = "kg"
            cost_recipe = billed_amount * price_value
            conversion = (
                f"{quantity} {ri.unit} → {liters} liter × densitas {density} g/ml = "
                f"{billed_amount.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)} kg"
            )
        else:
            row["reason"] = f"Satuan harga '{p_unit}' tidak didukung untuk satuan resep '{ri.unit}'."
            return row, None
    else:
        row["reason"] = f"Satuan resep '{ri.unit}' belum memiliki dasar konversi."
        return row, None

    cost_per_portion_raw = cost_recipe / servings
    row.update({
        "conversion": conversion,
        "bdd_applied": True,
        "billed_amount": float(billed_amount.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
        if billed_amount is not None else None,
        "billed_unit": billed_unit,
        "cost_per_portion": float(cost_per_portion_raw.quantize(Q2, rounding=ROUND_HALF_UP)),
        "cost_total_recipe": float(cost_recipe.quantize(Q2, rounding=ROUND_HALF_UP)),
        "cost_status": "DIHITUNG",
        "reason": None,
    })
    return row, cost_per_portion_raw


def _build_transparency(
    recipe: Recipe,
    rows_ri: list[RecipeIngredient],
    ingredients: dict[int, Ingredient],
    facts: dict[int, NutritionFact],
    prices: dict[int, Price],
    today: date,
) -> dict:
    servings = _dec(recipe.servings)
    if servings is None or servings <= 0:
        servings = Decimal("1")
    items: list[dict] = []
    total_raw = Decimal("0")
    valid_count = 0
    invalid_count = 0
    reference_dates: set[str] = set()
    oil_note = None
    for ri in rows_ri:
        ing = ingredients.get(ri.ingredient_id) if ri.ingredient_id else None
        nz = facts.get(ri.ingredient_id) if ri.ingredient_id else None
        price = prices.get(ri.ingredient_id) if ri.ingredient_id else None
        row, line_raw = _hitung_baris(ri, ing, nz, price, servings, today)
        items.append(row)
        if row["oil_retention_note"]:
            oil_note = OIL_RETENTION_NOTE
        if line_raw is not None:
            valid_count += 1
            total_raw += line_raw
            if row.get("price_source_date"):
                reference_dates.add(str(row["price_source_date"]))
        else:
            invalid_count += 1

    total_per_portion = (
        total_raw.quantize(Q2, rounding=ROUND_HALF_UP) if valid_count > 0 else None
    )
    total_rounded = (
        int(total_per_portion.quantize(Q0, rounding=ROUND_HALF_UP))
        if total_per_portion is not None else None
    )
    complete = bool(items) and invalid_count == 0
    missing = [r["name"] for r in items if r["cost_per_portion"] is None]
    stored = float(recipe.estimated_cost) if recipe.estimated_cost is not None else None
    return {
        "currency": "IDR",
        "per": "porsi",
        "servings": int(servings),
        "complete": complete,
        "status": "LENGKAP" if complete else "BELUM_LENGKAP",
        "status_label": "Estimasi lengkap" if complete else "Belum lengkap",
        "computed_total_per_portion": float(total_per_portion) if total_per_portion is not None else None,
        "computed_total_per_portion_rounded": total_rounded,
        "valid_count": valid_count,
        "invalid_count": invalid_count,
        "total_ingredients": len(items),
        "missing_ingredients": missing,
        "price_reference_dates": sorted(reference_dates),
        "price_reference_date_latest": max(reference_dates) if reference_dates else None,
        "existing_recipe_estimated_cost": stored,
        "matches_existing_estimate": (
            total_rounded == int(round(stored)) if complete and stored is not None and total_rounded is not None else None
        ),
        "oil_retention_note": oil_note,
        "disclaimer": COST_DISCLAIMER,
        "ingredients": items,
    }


def hitung_rincian_biaya_banyak(
    db: Session, recipes: list[Recipe], *, today: date | None = None
) -> dict[int, dict]:
    """Hitung rincian biaya bahan untuk banyak resep dengan query bulk."""
    if not recipes:
        return {}
    today = today or date.today()
    ids = [r.id for r in recipes]
    ri_rows = db.scalars(
        select(RecipeIngredient)
        .where(RecipeIngredient.recipe_id.in_(ids))
        .order_by(RecipeIngredient.recipe_id, RecipeIngredient.id)
    ).all()
    by_recipe: dict[int, list[RecipeIngredient]] = {}
    for ri in ri_rows:
        by_recipe.setdefault(ri.recipe_id, []).append(ri)
    ing_ids = {ri.ingredient_id for ri in ri_rows if ri.ingredient_id is not None}
    ingredients = {
        i.id: i for i in db.scalars(select(Ingredient).where(Ingredient.id.in_(ing_ids))).all()
    } if ing_ids else {}
    facts = {
        f.ingredient_id: f
        for f in db.scalars(select(NutritionFact).where(NutritionFact.ingredient_id.in_(ing_ids))).all()
    } if ing_ids else {}
    prices = _price_candidate_map(db, ing_ids)
    return {
        r.id: _build_transparency(
            r, by_recipe.get(r.id, []), ingredients, facts, prices, today
        )
        for r in recipes
    }


def hitung_rincian_biaya(db: Session, recipe: Recipe, *, today: date | None = None) -> dict:
    return hitung_rincian_biaya_banyak(db, [recipe], today=today)[recipe.id]


def _norm_name(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _warung_out(
    obs: MarketPriceObservation,
    menu: MarketMenu,
    vendor: MarketVendor,
    today: date,
) -> dict:
    eff = _effective_status(obs.verification_status, obs.expires_at, today)
    return {
        "id": obs.id,
        "vendor_id": vendor.id,
        "vendor_name": vendor.vendor_name,
        "vendor_type": vendor.vendor_type,
        "kabupaten_kota": vendor.kabupaten_kota,
        "location": obs.location or vendor.location or vendor.address,
        "vendor_menu_name": menu.vendor_menu_name,
        "standardized_menu_name": menu.standardized_menu_name,
        "menu_category": menu.menu_category,
        "menu_form": menu.menu_form,
        "serving_description": menu.serving_description,
        "observed_price_idr": obs.observed_price_idr,
        "original_unit": obs.original_unit,
        "normalized_price": float(obs.normalized_price) if obs.normalized_price is not None else None,
        "normalized_unit": obs.normalized_unit,
        "source_name": obs.source_name,
        "source_url": obs.source_url,
        "source_type": obs.source_type,
        "source_date": obs.source_date.isoformat() if obs.source_date else None,
        "collected_at": obs.collected_at.isoformat() if obs.collected_at else None,
        "verification_status": obs.verification_status,
        "effective_status": eff or obs.verification_status,
        "expires_at": obs.expires_at.isoformat() if obs.expires_at else None,
        "notes": obs.notes,
    }


def _observasi_warung_query(db: Session):
    return (
        db.query(MarketPriceObservation, MarketMenu, MarketVendor)
        .join(MarketMenu, MarketMenu.id == MarketPriceObservation.market_menu_id)
        .join(MarketVendor, MarketVendor.id == MarketMenu.vendor_id)
        .filter(
            MarketVendor.vendor_type == "WARUNG_MAKAN",
            MarketVendor.is_active.is_(True),
            MarketMenu.is_active.is_(True),
            MarketPriceObservation.verification_status != "REJECTED",
        )
        .order_by(
            MarketVendor.vendor_name.asc(),
            MarketMenu.vendor_menu_name.asc(),
            MarketPriceObservation.source_date.desc(),
            MarketPriceObservation.id.desc(),
        )
    )


def _observasi_warung_rows(db: Session) -> list:
    """Tabel market_* boleh belum ada di skema legacy/uji lama -> anggap kosong."""
    try:
        return _observasi_warung_query(db).all()
    except OperationalError:
        return []


def daftar_harga_warung_publik(db: Session, *, today: date | None = None) -> list[dict]:
    today = today or date.today()
    return [
        _warung_out(obs, menu, vendor, today)
        for obs, menu, vendor in _observasi_warung_rows(db)
    ]


def harga_warung_untuk_resep(
    db: Session, recipe: Recipe, *, today: date | None = None
) -> list[dict]:
    """Cocokkan PERSIS nama menu standar/nama menu warung dengan nama resep.

    Tidak memakai kemiripan/fuzzy. Admin dapat mengisi `standardized_menu_name`
    pada menu warung agar terhubung ke nama resep.
    """
    today = today or date.today()
    target = _norm_name(recipe.name)
    if not target:
        return []
    hasil: list[dict] = []
    for obs, menu, vendor in _observasi_warung_rows(db):
        names = {_norm_name(menu.standardized_menu_name), _norm_name(menu.vendor_menu_name)}
        if target in names:
            hasil.append(_warung_out(obs, menu, vendor, today))
    return hasil
