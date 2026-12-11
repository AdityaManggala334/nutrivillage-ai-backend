"""Router meal planner & daftar belanja — tersimpan di database.

- `meal_plans`          : jadwal menu per pengguna + pekan (FR-26, FR-27, FR-28)
- `shopping_lists`      : satu daftar belanja per pengguna (FR-16, FR-17, FR-29)
- `shopping_list_items` : bahan pada daftar belanja (FR-15)

Daftar belanja di-*generate* dari jadwal (`week_id` → semua resep yang
dijadwalkan) atau digabung dari satu resep (`recipe_id`), lalu disimpan sebagai
baris tabel sehingga status "centang" dan catatan tetap ada antar sesi.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models.enums import DayOfWeek, MealType, MbgSlot, PriceStatus
from app.models.planning import MealPlan, ShoppingList, ShoppingListItem
from app.models.price import Price
from app.models.recipe import Recipe
from app.models.user import User
from app.schemas.master import RecipeOut
from app.schemas.planning import (
    MealPlanCopyIn,
    MealPlanIn,
    MealPlanOut,
    MealPlanRemovedOut,
    ShoppingGenerateIn,
    ShoppingItemManualIn,
    ShoppingItemOut,
    ShoppingListOut,
    ShoppingPatchIn,
)

router = APIRouter(tags=["planning"])

_DEFAULT_WEEK = "pekan-ini"
_DEFAULT_LIST_TITLE = "Daftar Belanja Pekan Ini (Senin - Minggu)"

_DAY_ORDER: dict[DayOfWeek, int] = {day: index for index, day in enumerate(DayOfWeek)}
_SLOT_ORDER: dict[MealType, int] = {slot: index for index, slot in enumerate(MealType)}
#: Urutan komponen paket MBG (BGN: Isi Piringku + susu).
_MBG_ORDER: dict[MbgSlot, int] = {slot: index for index, slot in enumerate(MbgSlot)}


def _scope_filters(
    school_id: int | None, group_id: int | None, sppg_only: bool = False
) -> list:
    """Filter cakupan: keluarga (NULL) atau paket MBG satu kelompok.

    Baris keluarga dan baris SPPG berbagi tabel, jadi tiap kueri wajib memilih
    salah satu cakupan — tanpa ini rencana satu sekolah ikut terbaca di pekan
    keluarga. ``sppg_only`` dipakai ringkasan dashboard: semua paket MBG milik
    pengguna, tanpa mengikutkan jadwal keluarga.
    """
    if school_id is None and group_id is None:
        if sppg_only:
            return [MealPlan.school_id.isnot(None)]
        return [MealPlan.school_id.is_(None), MealPlan.mbg_slot.is_(None)]
    filters = []
    if school_id is not None:
        filters.append(MealPlan.school_id == school_id)
    if group_id is not None:
        filters.append(MealPlan.beneficiary_group_id == group_id)
    return filters


def _sort_key(row: MealPlan) -> tuple[int, int, int, int]:
    return (
        _DAY_ORDER.get(row.day_of_week, 99),
        _MBG_ORDER.get(row.mbg_slot, 99) if row.mbg_slot else 0,
        _SLOT_ORDER.get(row.meal_type, 99),
        row.id,
    )


# --------------------------------------------------------------------- #
# Meal planner (FR-26 s.d. FR-28)                                       #
# --------------------------------------------------------------------- #
def _recipe_map(db: Session, recipe_ids: set[int]) -> dict[int, Recipe]:
    if not recipe_ids:
        return {}
    rows = db.query(Recipe).filter(Recipe.id.in_(recipe_ids)).all()
    return {int(row.id): row for row in rows}


def _meal_out(entry: MealPlan, recipes: dict[int, Recipe]) -> MealPlanOut:
    recipe = recipes.get(int(entry.recipe_id)) if entry.recipe_id else None
    return MealPlanOut(
        id=entry.id,
        week_id=entry.week_id or _DEFAULT_WEEK,
        day=entry.day_of_week,
        slot=entry.meal_type,
        note=entry.note or "",
        recipe=RecipeOut.model_validate(recipe) if recipe is not None else None,
        school_id=entry.school_id,
        group_id=entry.beneficiary_group_id,
        mbg_slot=entry.mbg_slot,
    )


@router.get("/meal-plans", response_model=list[MealPlanOut])
def list_meal_plans(
    week_id: str = _DEFAULT_WEEK,
    school_id: int | None = None,
    group_id: int | None = None,
    scope: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[MealPlanOut]:
    rows = (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == user.id,
            MealPlan.week_id == week_id,
            *_scope_filters(school_id, group_id, sppg_only=scope == "sppg"),
        )
        .all()
    )
    rows.sort(key=_sort_key)
    recipes = _recipe_map(db, {row.recipe_id for row in rows if row.recipe_id})
    return [_meal_out(row, recipes) for row in rows]


@router.post("/meal-plans", response_model=MealPlanOut, status_code=status.HTTP_201_CREATED)
def assign_meal_plan(
    payload: MealPlanIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MealPlanOut:
    recipe = db.get(Recipe, payload.recipe_id)
    if recipe is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resep tidak ditemukan")

    # Upsert: satu resep per (pengguna, pekan, hari, waktu makan, komponen MBG).
    (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == user.id,
            MealPlan.week_id == payload.week_id,
            MealPlan.day_of_week == payload.day,
            MealPlan.meal_type == payload.slot,
            *_scope_filters(payload.school_id, payload.group_id),
            MealPlan.mbg_slot == payload.mbg_slot
            if payload.mbg_slot is not None
            else MealPlan.mbg_slot.is_(None),
        )
        .delete(synchronize_session=False)
    )

    entry = MealPlan(
        user_id=user.id,
        recipe_id=recipe.id,
        day_of_week=payload.day,
        meal_type=payload.slot,
        week_id=payload.week_id,
        note=payload.note.strip() or None,
        school_id=payload.school_id,
        beneficiary_group_id=payload.group_id,
        mbg_slot=payload.mbg_slot,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return _meal_out(entry, {int(recipe.id): recipe})


@router.post("/meal-plans/copy", response_model=list[MealPlanOut])
def copy_meal_plan_day(
    payload: MealPlanCopyIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[MealPlanOut]:
    """Salin seluruh menu satu hari ke hari lain (timpa hari tujuan).

    Dilakukan dalam satu transaksi: bila penyalinan gagal, jadwal hari tujuan
    tidak tertinggal setengah jadi.
    """
    if payload.from_day == payload.to_day:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Hari asal dan hari tujuan harus berbeda",
        )

    source = (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == user.id,
            MealPlan.week_id == payload.week_id,
            MealPlan.day_of_week == payload.from_day,
            *_scope_filters(payload.school_id, payload.group_id),
        )
        .all()
    )
    if not source:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Hari asal belum punya menu untuk disalin",
        )

    (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == user.id,
            MealPlan.week_id == payload.week_id,
            MealPlan.day_of_week == payload.to_day,
            *_scope_filters(payload.school_id, payload.group_id),
        )
        .delete(synchronize_session=False)
    )
    for entry in source:
        db.add(
            MealPlan(
                user_id=user.id,
                recipe_id=entry.recipe_id,
                day_of_week=payload.to_day,
                meal_type=entry.meal_type,
                week_id=payload.week_id,
                note=entry.note,
                school_id=entry.school_id,
                beneficiary_group_id=entry.beneficiary_group_id,
                mbg_slot=entry.mbg_slot,
            )
        )
    db.commit()

    rows = (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == user.id,
            MealPlan.week_id == payload.week_id,
            MealPlan.day_of_week == payload.to_day,
            *_scope_filters(payload.school_id, payload.group_id),
        )
        .all()
    )
    rows.sort(key=_sort_key)
    recipes = _recipe_map(db, {row.recipe_id for row in rows if row.recipe_id})
    return [_meal_out(row, recipes) for row in rows]


@router.delete("/meal-plans", response_model=MealPlanRemovedOut)
def remove_meal_plan(
    entry_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MealPlanRemovedOut:
    entry = db.get(MealPlan, entry_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Jadwal tidak ditemukan")
    if entry.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bukan jadwal Anda")
    db.delete(entry)
    db.commit()
    return MealPlanRemovedOut(entry_id=entry_id)


# --------------------------------------------------------------------- #
# Daftar belanja (FR-15, FR-16, FR-17, FR-29)                           #
# --------------------------------------------------------------------- #
def _current_list(db: Session, user: User) -> ShoppingList | None:
    return (
        db.query(ShoppingList)
        .filter(ShoppingList.user_id == user.id)
        .order_by(ShoppingList.id.desc())
        .first()
    )


def _ensure_list(db: Session, user: User) -> ShoppingList:
    existing = _current_list(db, user)
    if existing is not None:
        return existing
    created = ShoppingList(user_id=user.id, title=_DEFAULT_LIST_TITLE, total_estimate=0)
    db.add(created)
    db.flush()
    return created


def _items_out(db: Session, list_id: int) -> list[ShoppingItemOut]:
    rows = (
        db.query(ShoppingListItem)
        .filter(ShoppingListItem.list_id == list_id)
        .order_by(ShoppingListItem.id.asc())
        .all()
    )
    return [
        ShoppingItemOut(
            id=row.id,
            name=row.name,
            quantity=float(row.quantity),
            unit=row.unit,
            estimated_price=float(row.estimated_price),
            checked=bool(row.checked),
        )
        for row in rows
    ]


def _list_out(db: Session, shopping_list: ShoppingList) -> ShoppingListOut:
    items = _items_out(db, shopping_list.id)
    return ShoppingListOut(
        id=shopping_list.id,
        title=shopping_list.title,
        note=shopping_list.notes or "",
        total_estimated_cost=sum(item.estimated_price for item in items),
        generated_at=shopping_list.created_at,
        items=items,
    )


def _aggregate(db: Session, recipes: list[Recipe]) -> list[tuple[str, str, float, float]]:
    """Jumlahkan bahan per (nama, satuan) seperti pada versi sebelumnya.

    Harga baris resep bisa 0 (impor dataset tidak mengisinya). Bila begitu,
    harga dihitung dari harga bahan terbaru yang sudah disetujui: gram/1000 ×
    harga per kg. Tanpa ini daftar belanja selalu Rp 0.
    """
    bahan_ids = {
        int(item.ingredient_id)
        for recipe in recipes
        for item in recipe.ingredients
        if item.ingredient_id
    }
    harga_kg = _harga_bahan(db, bahan_ids)
    agg: dict[tuple[str, str], list[float]] = {}
    for recipe in recipes:
        for item in recipe.ingredients:
            quantity = float(item.quantity)
            if quantity <= 0:
                continue
            harga = float(item.estimated_price or 0)
            if harga <= 0 and item.unit == "g" and item.ingredient_id:
                per_kg = harga_kg.get(int(item.ingredient_id))
                if per_kg:
                    harga = quantity / 1000 * per_kg
            bucket = agg.setdefault((item.name, item.unit), [0.0, 0.0])
            bucket[0] += quantity
            bucket[1] += harga
    return [
        (name, unit, quantity, price)
        for (name, unit), (quantity, price) in agg.items()
    ]


def _harga_bahan(db: Session, ingredient_ids: set[int]) -> dict[int, float]:
    """Harga per kg terbaru yang sudah disetujui, dipetakan per bahan.

    Sebagian bahan (santan, minyak) hanya punya harga per liter. 1 liter
    dianggap 1 kg — cukup untuk estimasi rupiah; satuan ml/densitas resmi
    perlu tabel konversi sendiri.
    """
    if not ingredient_ids:
        return {}
    rows = (
        db.query(Price)
        .filter(
            Price.ingredient_id.in_(ingredient_ids),
            Price.status == PriceStatus.APPROVED,
            Price.unit.in_(("kg", "liter", "l")),
        )
        .order_by(Price.recorded_date.desc(), Price.id.desc())
        .all()
    )
    harga: dict[int, float] = {}
    for row in rows:
        harga.setdefault(int(row.ingredient_id), float(row.price))
    return harga


def _week_recipes(
    db: Session,
    user: User,
    week_id: str,
    school_id: int | None = None,
    group_id: int | None = None,
) -> list[Recipe]:
    entries = (
        db.query(MealPlan)
        .filter(
            MealPlan.user_id == user.id,
            MealPlan.week_id == week_id,
            *_scope_filters(school_id, group_id),
        )
        .all()
    )
    recipe_ids = {entry.recipe_id for entry in entries if entry.recipe_id}
    if not recipe_ids:
        return []
    return list(_recipe_map(db, recipe_ids).values())


def _apply_recipes(
    db: Session,
    user: User,
    recipes: list[Recipe],
    *,
    replace: bool,
) -> ShoppingList:
    shopping_list = _ensure_list(db, user)

    # Centang dipertahankan untuk bahan yang masih ada di jadwal baru.
    # Catatan belanja tidak disentuh: itu tulisan pengguna, bukan turunan jadwal.
    previous_checked = {
        (item.name, item.unit): bool(item.checked) for item in shopping_list.items
    }
    if replace:
        for item in list(shopping_list.items):
            db.delete(item)
        shopping_list.title = _DEFAULT_LIST_TITLE
        db.flush()
        existing: dict[tuple[str, str], ShoppingListItem] = {}
    else:
        existing = {(item.name, item.unit): item for item in shopping_list.items}

    for name, unit, quantity, price in _aggregate(db, recipes):
        found = existing.get((name, unit))
        if found is not None:
            found.quantity = float(found.quantity) + quantity
            found.estimated_price = float(found.estimated_price) + price
        else:
            db.add(
                ShoppingListItem(
                    list_id=shopping_list.id,
                    name=name,
                    unit=unit,
                    quantity=quantity,
                    estimated_price=price,
                    checked=previous_checked.get((name, unit), False),
                )
            )

    db.flush()
    shopping_list.total_estimate = sum(
        item.estimated_price
        for item in _items_out(db, shopping_list.id)
    )
    shopping_list.created_at = datetime.now()
    db.commit()
    db.refresh(shopping_list)
    return shopping_list


@router.get("/shopping-list", response_model=ShoppingListOut)
def get_shopping_list(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ShoppingListOut:
    shopping_list = _current_list(db, user)
    if shopping_list is None:
        # Belum pernah dibuat → daftar kosong tanpa membuat baris percuma.
        return ShoppingListOut(
            id=0,
            title=_DEFAULT_LIST_TITLE,
            note="",
            total_estimated_cost=0,
            generated_at=datetime.now(),
            items=[],
        )
    return _list_out(db, shopping_list)


@router.post("/shopping-list", response_model=ShoppingListOut, status_code=status.HTTP_201_CREATED)
def generate_shopping_list(
    payload: ShoppingGenerateIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ShoppingListOut:
    if payload.recipe_id is not None:
        recipe = db.get(Recipe, payload.recipe_id)
        if recipe is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Resep tidak ditemukan"
            )
        shopping_list = _apply_recipes(db, user, [recipe], replace=False)
    elif payload.week_id is not None:
        recipes = _week_recipes(
            db, user, payload.week_id, payload.school_id, payload.group_id
        )
        shopping_list = _apply_recipes(db, user, recipes, replace=True)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Isi week_id atau recipe_id",
        )
    return _list_out(db, shopping_list)


@router.post("/shopping-list/item", response_model=ShoppingListOut, status_code=status.HTTP_201_CREATED)
def add_manual_shopping_item(
    payload: ShoppingItemManualIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ShoppingListOut:
    """FR-06: tambah bahan secara manual ke daftar belanja aktif.

    SKPL V4 FR-06: "menambah bahan (dari Meal Planner, hasil rekomendasi
    Explore, atau manual)" — jalur manual ini yang sebelumnya belum ada.
    """
    shopping_list = _ensure_list(db, user)
    db.add(
        ShoppingListItem(
            list_id=shopping_list.id,
            ingredient_id=None,
            name=payload.name.strip(),
            quantity=payload.quantity,
            unit=payload.unit.strip(),
            estimated_price=payload.estimated_price,
            checked=False,
        )
    )
    db.commit()
    db.refresh(shopping_list)
    return _list_out(db, shopping_list)


@router.patch("/shopping-list", response_model=ShoppingListOut)
def patch_shopping_list(
    payload: ShoppingPatchIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ShoppingListOut:
    shopping_list = _ensure_list(db, user)

    if payload.item_id is not None:
        item = (
            db.query(ShoppingListItem)
            .filter(
                ShoppingListItem.id == payload.item_id,
                ShoppingListItem.list_id == shopping_list.id,
            )
            .first()
        )
        if item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Bahan tidak ditemukan"
            )
        item.checked = (not item.checked) if payload.checked is None else payload.checked
    elif payload.note is not None:
        shopping_list.notes = payload.note
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Isi item_id atau note",
        )

    db.commit()
    db.refresh(shopping_list)
    return _list_out(db, shopping_list)


@router.delete("/shopping-list", response_model=ShoppingListOut)
def delete_shopping_item(
    item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ShoppingListOut:
    shopping_list = _current_list(db, user)
    if shopping_list is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Daftar belanja belum ada"
        )

    item = (
        db.query(ShoppingListItem)
        .filter(
            ShoppingListItem.id == item_id,
            ShoppingListItem.list_id == shopping_list.id,
        )
        .first()
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Bahan tidak ditemukan"
        )

    db.delete(item)
    db.flush()
    shopping_list.total_estimate = sum(
        row.estimated_price for row in _items_out(db, shopping_list.id)
    )
    db.commit()
    db.refresh(shopping_list)
    return _list_out(db, shopping_list)
