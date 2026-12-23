"""Router publik katalog resep (FR-10).

Endpoint terbuka (tanpa autentikasi) — mendukung "Lihat Menu Tanpa Daftar".
CRUD admin untuk resep ada di `app/routers/master.py` (`/admin/recipes`).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.recipe import Recipe
from app.schemas.master import RecipeOut
from app.services.engine_data import bangun_snapshot
from app.services.recipe_cost_transparency import (
    harga_warung_untuk_resep,
    hitung_rincian_biaya_banyak,
)
from app.services.recipe_quality import bangun_kualitas_bahan

router = APIRouter(prefix="/recipes", tags=["recipes"])


def _lengkapi_meta(out: RecipeOut, menu: dict | None) -> RecipeOut:
    menu = menu or {}
    out.nutrition_quality = menu.get('gizi_meta') or {}
    out.allergen_quality = menu.get('alergen_meta') or {}
    out.availability_meta = menu.get('ketersediaan_meta') or {}
    out.source_meta = menu.get('sumber_meta') or {}
    if out.eligibility_resep and not out.eligibility_reason:
        out.eligibility_reason = {
            'DEVELOPMENT_CALCULATION': 'Dapat digunakan untuk pengembangan/pengujian; belum tervalidasi penuh untuk produksi.',
            'DISPLAY_ONLY': 'Hanya untuk tampilan katalog; tidak digunakan dalam perhitungan/rekomendasi aktif.',
            'QUARANTINED': 'Resep dalam karantina; tidak memenuhi syarat rekomendasi aktif.',
        }.get(out.eligibility_resep)
    return out


@router.get("", response_model=list[RecipeOut])
def list_recipes(db: Session = Depends(get_db)) -> list[RecipeOut]:
    # Jika dataset final aktif ada, katalog publik hanya memuat resep final
    # (legacy tetap untuk histori). Status eligibility dibawa ke response.
    ada_final = db.query(Recipe).filter(Recipe.dataset_version == 'FINAL_5B311', Recipe.is_active.is_(True)).first()
    q = db.query(Recipe)
    if ada_final is not None:
        q = q.filter(Recipe.dataset_version == 'FINAL_5B311', Recipe.is_active.is_(True))
    resep = q.order_by(Recipe.name).all()
    snapshot = bangun_snapshot(db)
    rincian = hitung_rincian_biaya_banyak(db, resep)
    hasil = []
    for r in resep:
        out = _lengkapi_meta(RecipeOut.model_validate(r), snapshot['menu'].get(str(r.id)))
        out.cost_transparency = rincian.get(r.id)
        hasil.append(out)
    return hasil


@router.get("/{recipe_id}", response_model=RecipeOut)
def get_recipe(recipe_id: int, db: Session = Depends(get_db)) -> RecipeOut:
    recipe = db.get(Recipe, recipe_id)
    if recipe is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resep tidak ditemukan.")
    snapshot = bangun_snapshot(db)
    menu = snapshot['menu'].get(str(recipe.id))
    out = _lengkapi_meta(RecipeOut.model_validate(recipe), menu)
    out.ingredient_quality = bangun_kualitas_bahan(db, recipe.id, menu)
    out.cost_transparency = hitung_rincian_biaya_banyak(db, [recipe]).get(recipe.id)
    out.warung_prices = harga_warung_untuk_resep(db, recipe)
    return out
