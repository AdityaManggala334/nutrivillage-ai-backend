"""Uji Stage 5B.3.24 — transparansi biaya bahan per porsi, pembanding warung, admin."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
settings.scraper_enabled = False

from app.db.session import Base, engine, get_db  # noqa: E402
import app.models  # noqa: E402,F401
from app.models import enums  # noqa: E402
from app.models.catalog import Ingredient, NutritionFact, Region  # noqa: E402
from app.models.market import (  # noqa: E402
    MarketMenu, MarketPriceObservation, MarketPriceStatusHistory, MarketVendor,
)
from app.models.price import Price, PriceHistory, ScrapedPrice  # noqa: E402
from app.models.recipe import Recipe, RecipeIngredient  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.services.recipe_cost_transparency import (  # noqa: E402
    daftar_harga_warung_publik,
    harga_warung_untuk_resep,
    hitung_rincian_biaya,
)
from app.services.siskaperbapo import _extract_csrf_token  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        yield session
    Base.metadata.drop_all(bind=engine)


def _token(user: User) -> str:
    from app.core.security import create_access_token

    return create_access_token(
        user_id=user.id, name=user.name, email=user.email, role=user.role.value,
        created_at=user.created_at, token_version=user.token_version,
    )


def _seed(db):
    region = Region(name="Kabupaten Madiun", province="Jawa Timur")
    admin = User(name="Admin Uji", email="admin.5b324@contoh.id",
                 password_hash="x", role=UserRole.ADMIN)
    user = User(name="User Uji", email="user.5b324@contoh.id",
                password_hash="x", role=UserRole.USER)
    petugas = User(name="SPPG Uji", email="sppg.5b324@contoh.id",
                   password_hash="x", role=UserRole.PETUGAS_SPPG)
    db.add_all([region, admin, user, petugas])
    db.flush()
    return region, admin, user, petugas


def _resep(db, name, servings, ingredients):
    recipe = Recipe(
        name=name, servings=servings, dataset_version="FINAL_5B311",
        is_active=True, eligibility_resep="PRODUCTION_CALCULATION",
        category="Makanan Utama", steps=[], tags=[],
    )
    db.add(recipe)
    db.flush()
    for ing, qty, unit in ingredients:
        db.add(RecipeIngredient(
            recipe_id=recipe.id, ingredient_id=ing.id, name=ing.name,
            quantity=qty, unit=unit,
        ))
    db.commit()
    db.refresh(recipe)
    return recipe


def _bahan(db, name, unit="g", bdd=100, density=None, calories=100):
    ing = Ingredient(
        name=name, category="Pokok", unit=unit, is_active=True,
        dataset_version="FINAL_5B311", density_g_per_ml=density,
    )
    db.add(ing)
    db.flush()
    db.add(NutritionFact(
        ingredient_id=ing.id, calories=calories, protein=5, carbs=10, fat=1,
        fiber=1, bdd_percent=bdd,
    ))
    return ing


def _harga(db, ing, price, unit="kg", status=enums.PriceStatus.APPROVED,
           verification="REVIEWED", expires=None, source_date=None):
    row = Price(
        ingredient_id=ing.id, price=Decimal(str(price)), unit=unit,
        recorded_date=date(2026, 12, 21), source_type=enums.PriceSourceType.MANUAL,
        source="uji", status=status, verification_status=verification,
        expires_at=expires, source_date=source_date or date(2026, 12, 21),
        original_price=Decimal(str(price)), original_unit=unit,
        normalized_price=Decimal(str(price)), normalized_unit=unit,
        source_name="Sumber Uji", eligibility_harga="PRODUCTION_CALCULATION",
    )
    db.add(row)
    db.flush()
    return row


# ---------------------------------------------------------------- biaya bahan
def test_biaya_lengkap_bdd_dan_total_per_porsi(db):
    beras = _bahan(db, "Beras uji", bdd=100)
    ayam = _bahan(db, "Ayam uji", bdd=80)
    _harga(db, beras, 15000)
    _harga(db, ayam, 40000)
    recipe = _resep(db, "Resep Lengkap", 2, [(beras, 200, "g"), (ayam, 100, "g")])

    out = hitung_rincian_biaya(db, recipe, today=date(2026, 12, 23))
    assert out["complete"] is True and out["status"] == "LENGKAP"
    # beras: 200/1000*15000 = 3000; ayam: (100/0.8)/1000*40000 = 5000
    # total resep 8000 / 2 porsi = 4000
    assert out["computed_total_per_portion_rounded"] == 4000
    assert out["valid_count"] == 2 and out["invalid_count"] == 0
    baris = {r["name"]: r for r in out["ingredients"]}
    assert baris["Beras uji"]["cost_per_portion"] == 1500.0
    assert baris["Ayam uji"]["cost_per_portion"] == 2500.0
    assert "BDD 80" in baris["Ayam uji"]["conversion"]
    assert baris["Ayam uji"]["bdd_applied"] is True


def test_harga_unverified_expired_dan_hilang_bukan_nol_dan_total_parsial(db):
    beras = _bahan(db, "Beras uji")
    tempe = _bahan(db, "Tempe uji")
    telur = _bahan(db, "Telur uji")
    ketumbar = _bahan(db, "Ketumbar uji")
    _harga(db, beras, 15000)
    _harga(db, tempe, 18000, status=enums.PriceStatus.PENDING,
           verification="UNVERIFIED")
    _harga(db, telur, 27000, expires=date(2026, 1, 1))
    recipe = _resep(db, "Resep Parsial", 1, [
        (beras, 100, "g"), (tempe, 100, "g"), (telur, 100, "g"),
        (ketumbar, 100, "g"),
    ])
    out = hitung_rincian_biaya(db, recipe, today=date(2026, 12, 23))
    assert out["complete"] is False and out["status"] == "BELUM_LENGKAP"
    assert out["valid_count"] == 1 and out["invalid_count"] == 3
    baris = {r["name"]: r for r in out["ingredients"]}
    assert baris["Beras uji"]["cost_per_portion"] == 1500.0
    for nama in ("Tempe uji", "Telur uji", "Ketumbar uji"):
        assert baris[nama]["cost_per_portion"] is None
        assert baris[nama]["cost_status"] == "BELUM_DIHITUNG"
        assert baris[nama]["reason"]
    assert "UNVERIFIED" in baris["Tempe uji"]["reason"]
    assert "EXPIRED" in baris["Telur uji"]["reason"]
    assert "Belum ada data harga" in baris["Ketumbar uji"]["reason"]
    assert set(out["missing_ingredients"]) == {"Tempe uji", "Telur uji", "Ketumbar uji"}
    # total parsial hanya dari bahan valid, bukan menganggap bahan lain 0
    assert out["computed_total_per_portion"] == 1500.0


def test_konversi_volume_tanpa_asumsi_densitas_dan_dengan_densitas(db):
    air = _bahan(db, "Air uji", unit="ml", density=None)
    santan = _bahan(db, "Santan uji", unit="ml", density=Decimal("0.95"))
    _harga(db, air, 3000, unit="kg")  # harga per kg, densitas tidak ada
    _harga(db, santan, 20000, unit="liter")
    recipe = _resep(db, "Resep Cair", 1, [(air, 100, "ml"), (santan, 200, "ml")])

    out = hitung_rincian_biaya(db, recipe, today=date(2026, 12, 23))
    baris = {r["name"]: r for r in out["ingredients"]}
    assert baris["Air uji"]["cost_per_portion"] is None
    assert "densitas" in baris["Air uji"]["reason"].lower()
    # santan: 0.2 L * 20000 = 4000 (harga per liter, BDD 100)
    assert baris["Santan uji"]["cost_per_portion"] == 4000.0
    assert out["complete"] is False  # air belum dapat dihitung

    # densitas valid -> ml ke kg memakai densitas bahan
    air.density_g_per_ml = Decimal("1.0")
    db.commit()
    out2 = hitung_rincian_biaya(db, recipe, today=date(2026, 12, 23))
    baris2 = {r["name"]: r for r in out2["ingredients"]}
    assert baris2["Air uji"]["cost_per_portion"] == 300.0
    assert out2["complete"] is True


def test_minyak_dicatat_gunakan_bukan_terserap_dan_harga_liter(db):
    minyak = _bahan(db, "Minyak kelapa sawit uji", unit="ml", density=None)
    _harga(db, minyak, 18000, unit="liter")
    recipe = _resep(db, "Resep Goreng", 1, [(minyak, 50, "ml")])
    out = hitung_rincian_biaya(db, recipe, today=date(2026, 12, 23))
    baris = out["ingredients"][0]
    assert baris["cost_per_portion"] == 900.0
    assert "terserap" in baris["oil_retention_note"]


def test_harga_liter_untuk_satuan_gram_tidak_dikonversi_tanpa_densitas(db):
    bahan = _bahan(db, "Bahan uji", unit="g", density=None)
    _harga(db, bahan, 20000, unit="liter")
    recipe = _resep(db, "Resep Gram", 1, [(bahan, 100, "g")])
    out = hitung_rincian_biaya(db, recipe, today=date(2026, 12, 23))
    assert out["ingredients"][0]["cost_per_portion"] is None
    assert out["complete"] is False


# ---------------------------------------------------------------- warung & API
def _warung(db, *, status="UNVERIFIED", vendor_type="WARUNG_MAKAN", menu_name="Tempe Mendoan"):
    vendor = MarketVendor(
        vendor_name="Warung Uji", vendor_type=vendor_type,
        kabupaten_kota="Kabupaten Madiun", location="Madiun",
        source_name="Agregator Uji", source_type="PUBLIC_WEB_AGGREGATOR",
        source_date=date(2026, 12, 15), verification_status=status,
        is_active=True,
    )
    db.add(vendor)
    db.flush()
    menu = MarketMenu(
        vendor_id=vendor.id, vendor_menu_name=menu_name,
        standardized_menu_name=menu_name, menu_category="MAKANAN_LENGKAP",
        menu_form="KOMPONEN_TUNGGAL", source_name="Agregator Uji",
        source_type="PUBLIC_WEB_AGGREGATOR", source_date=date(2026, 12, 15),
        verification_status=status, is_active=True,
    )
    db.add(menu)
    db.flush()
    obs = MarketPriceObservation(
        market_menu_id=menu.id, observed_price_idr=15000,
        original_price=Decimal("15000"), original_unit="porsi",
        normalized_price=Decimal("15000"), normalized_unit="porsi",
        source_name="Agregator Uji", source_type="PUBLIC_WEB_AGGREGATOR",
        source_date=date(2026, 12, 15), verification_status=status,
        expires_at=date(2026, 12, 15) + timedelta(days=90),
    )
    db.add(obs)
    db.flush()
    db.add(MarketPriceStatusHistory(
        observation_id=obs.id, from_status=None, to_status=status,
        reason="uji",
    ))
    db.commit()
    return vendor, menu, obs


def test_harga_warung_hanya_cocok_persis_dan_tidak_masuk_biaya(db):
    region, admin, user, petugas = _seed(db)
    beras = _bahan(db, "Beras uji")
    _harga(db, beras, 15000)
    _resep(db, "Tempe Mendoan", 1, [(beras, 100, "g")])
    _resep(db, "Nasi Putih", 1, [(beras, 100, "g")])
    _warung(db, menu_name="Tempe Mendoan")
    _warung(db, menu_name="Tempe Mendoan Spesial")  # tidak boleh ikut cocok

    publik = daftar_harga_warung_publik(db, today=date(2026, 12, 23))
    assert len(publik) == 2
    assert all(p["verification_status"] == "UNVERIFIED" for p in publik)
    resep_mendoan = db.query(Recipe).filter_by(name="Tempe Mendoan").one()
    cocok = harga_warung_untuk_resep(db, resep_mendoan, today=date(2026, 12, 23))
    assert len(cocok) == 1 and cocok[0]["vendor_menu_name"] == "Tempe Mendoan"
    # harga warung tidak mengubah biaya resep
    out = hitung_rincian_biaya(db, resep_mendoan, today=date(2026, 12, 23))
    assert out["computed_total_per_portion"] == 1500.0


def test_endpoint_publik_dan_admin_rbac(db):
    from app.main import app

    region, admin, user, petugas = _seed(db)
    beras = _bahan(db, "Beras uji")
    _harga(db, beras, 15000)
    recipe = _resep(db, "Resep API", 1, [(beras, 100, "g")])
    _warung(db, menu_name="Resep API")

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        client = TestClient(app)
        res = client.get(f"/api/v1/recipes/{recipe.id}")
        assert res.status_code == 200
        body = res.json()
        assert body["cost_transparency"]["complete"] is True
        assert body["cost_transparency"]["computed_total_per_portion_rounded"] == 1500
        assert body["cost_transparency"]["ingredients"][0]["price_source_name"] == "Sumber Uji"
        assert len(body["warung_prices"]) == 1
        assert body["warung_prices"][0]["verification_status"] == "UNVERIFIED"

        res_pub = client.get("/api/v1/market-prices")
        assert res_pub.status_code == 200
        assert len(res_pub.json()) == 1

        # RBAC: tanpa token 401, user/SPPG 403, admin 200
        assert client.get("/api/v1/admin/prices/1/history").status_code in (401, 403)
        for u in (user, petugas):
            headers = {"Authorization": f"Bearer {_token(u)}"}
            assert client.get("/api/v1/admin/prices/1/history", headers=headers).status_code == 403
            assert client.get("/api/v1/admin/scraped-prices/1", headers=headers).status_code in (403, 405)
        admin_headers = {"Authorization": f"Bearer {_token(admin)}"}
        hist = client.get("/api/v1/admin/prices/1/history", headers=admin_headers)
        assert hist.status_code == 200

        # edit scraped pending: normalisasi & UNVERIFIED
        scraped = ScrapedPrice(
            tanggal=date(2026, 12, 21), wilayah="Kabupaten Madiun",
            komoditas="Susu Uji", satuan="Buah", harga=Decimal("1000"),
            source="SISKAPERBAPO Jatim", status=enums.PriceStatus.PENDING,
            verification_status="UNVERIFIED",
        )
        db.add(scraped)
        db.commit()
        scraped_id = scraped.id
        patch = client.patch(
            f"/api/v1/admin/scraped-prices/{scraped_id}",
            headers=admin_headers,
            json={"harga": 44000, "satuan": "400 gr/dos", "note": "koreksi satuan"},
        )
        assert patch.status_code == 200, patch.text
        data = patch.json()
        assert data["normalized_price"] == 110000.0 and data["normalized_unit"] == "kg"
        assert data["verification_status"] == "UNVERIFIED"
        assert data["status"] == "pending"

        # unreachable? verify endpoint not PATCH; ensure non-admin ditolak
        assert client.patch(
            f"/api/v1/admin/scraped-prices/{scraped_id}",
            headers={"Authorization": f"Bearer {_token(user)}"},
            json={"harga": 44000, "satuan": "400 gr/dos"},
        ).status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_csrf_token_scraper_diambil_dari_form():
    html = '<form><input type="hidden" name="csrf_token" value="abc&amp;123"></form>'
    assert _extract_csrf_token(html) == "abc&123"
    assert _extract_csrf_token("<form></form>") is None
