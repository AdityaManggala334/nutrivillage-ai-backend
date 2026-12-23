"""Endpoint publik read-only harga makanan siap santap (DISPLAY_ONLY).

Tidak memerlukan login dan tidak menyediakan mutasi. Data REJECTED dan
vendor/menu nonaktif tidak ditampilkan. Status UNVERIFIED tetap ditampilkan
apa adanya agar pengguna melihat label belum terverifikasi.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.market import PublicMarketPriceOut
from app.services.recipe_cost_transparency import daftar_harga_warung_publik

router = APIRouter(prefix="/market-prices", tags=["market-prices"])


@router.get("", response_model=list[PublicMarketPriceOut])
def list_market_prices_public(db: Session = Depends(get_db)) -> list[dict]:
    return daftar_harga_warung_publik(db)
