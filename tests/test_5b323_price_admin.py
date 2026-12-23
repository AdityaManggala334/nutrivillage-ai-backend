"""Uji Stage 5B.3.23 — harga bahan & siap santap, normalisasi, import, RBAC."""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "mig5b323", ROOT / "scripts" / "migrate_5b323_price_admin.py"
)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

_imp_spec = importlib.util.spec_from_file_location(
    "imp5b323", ROOT / "scripts" / "import_5b323_market_prices.py"
)
imp = importlib.util.module_from_spec(_imp_spec)
_imp_spec.loader.exec_module(imp)

from app.core.config import settings  # noqa: E402
settings.scraper_enabled = False  # uji tidak boleh memicu scraper jaringan

from app.db.session import Base, engine  # noqa: E402
import app.models  # noqa: E402,F401
from app.models import enums  # noqa: E402
from app.models.catalog import Ingredient, NutritionFact, Region  # noqa: E402
from app.models.market import (  # noqa: E402
    MarketMenu, MarketPriceObservation, MarketPriceStatusHistory, MarketVendor,
)
from app.models.price import Price, ScrapedPrice  # noqa: E402
from app.models.recipe import Recipe, RecipeIngredient  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.services.price_normalization import (  # noqa: E402
    normalize_ingredient_price, normalize_ready_to_eat_price,
)


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        yield session
    Base.metadata.drop_all(bind=engine)


def _seed(db):
    from app.core.security import create_access_token, hash_password

    region = Region(name="Kabupaten Madiun", province="Jawa Timur")
    beras = Ingredient(
        code="BP0001", name="Beras giling", category="Pokok", unit="g",
        is_active=True, dataset_version="FINAL_5B311", mbg_slot="pokok",
    )
    admin = User(name="Admin Uji", email="admin.5b323@contoh.id",
                 password_hash=hash_password("rahasia123"), role=UserRole.ADMIN)
    user = User(name="User Uji", email="user.5b323@contoh.id",
                password_hash="x", role=UserRole.USER)
    petugas = User(name="SPPG Uji", email="sppg.5b323@contoh.id",
                   password_hash="x", role=UserRole.PETUGAS_SPPG)
    db.add_all([region, beras, admin, user, petugas])
    db.flush()
    db.add(NutritionFact(
        ingredient_id=beras.id, calories=360, protein=7, carbs=79, fat=0.5,
        fiber=1, bdd_percent=100,
    ))
    resep = Recipe(name="Nasi Uji 5B323", servings=2, dataset_version="FINAL_5B311",
                   is_active=True, eligibility_resep="PRODUCTION_CALCULATION")
    db.add(resep)
    db.flush()
    db.add(RecipeIngredient(
        recipe_id=resep.id, ingredient_id=beras.id, name="Beras giling",
        quantity=100, unit="g",
    ))
    # Harga bahan yang sudah approved untuk mesin (15000/kg)
    db.add(Price(
        ingredient_id=beras.id, region_id=region.id, price=Decimal("15000"),
        unit="kg", recorded_date=date(2026, 12, 19),
        source_type=enums.PriceSourceType.MANUAL, source="uji awal",
        status=enums.PriceStatus.APPROVED,
    ))
    db.commit()
    db.refresh(beras)
    db.refresh(admin)
    return region, beras, admin, user, petugas, resep


def _token(user: User) -> str:
    from app.core.security import create_access_token

    return create_access_token(
        user_id=user.id, name=user.name, email=user.email, role=user.role.value,
        created_at=user.created_at, token_version=user.token_version,
    )


# ---------------------------------------------------------------- normalisasi
def test_normalisasi_decimal_satuan_dan_tanpa_asumsi_densitas():
    a = normalize_ingredient_price("40000", "400 gr/dos")
    assert a["normalized_price"] == Decimal("100000.0000")
    assert a["normalized_unit"] == "kg"
    assert a["original_unit"] == "400 gr/dos"

    b = normalize_ingredient_price("22000", "1 liter")
    assert b["normalized_price"] == Decimal("22000.0000")
    assert b["normalized_unit"] == "liter"  # tidak diubah ke kg tanpa densitas

    c = normalize_ingredient_price("15000", "kg")
    assert c["normalized_price"] == Decimal("15000.0000")

    d = normalize_ingredient_price("1000", "Buah")
    assert d["normalized_price"] is None and d["normalized_unit"] is None
    assert "tidak memiliki berat/isi" in d["note"]

    # package_size 0 tidak boleh membagi nol
    e = normalize_ingredient_price("5000", "paket", package_size=0, package_unit="g")
    assert e["normalized_price"] is None
    assert "dilewati" in e["note"]

    # satuan massa dengan ukuran kemasan tidak dikonversi ganda
    f = normalize_ingredient_price("10000", "kg", package_size=500, package_unit="g")
    assert f["normalized_price"] == Decimal("10000.0000")
    assert f["normalized_unit"] == "kg"

    with pytest.raises(ValueError):
        normalize_ingredient_price(0, "kg")


def test_normalisasi_siap_santap_per_penyajian_bukan_per_100g():
    r = normalize_ready_to_eat_price(12000, "porsi")
    assert r["normalized_price"] == Decimal("12000")
    assert r["normalized_unit"] == "porsi"
    assert "100 g" in r["note"]
    with pytest.raises(ValueError):
        normalize_ready_to_eat_price(12000, "100g")
    with pytest.raises(ValueError):
        normalize_ready_to_eat_price(12000, "gram")
    with pytest.raises(ValueError):
        normalize_ready_to_eat_price(12000.5, "porsi")
    with pytest.raises(ValueError):
        normalize_ready_to_eat_price(0, "porsi")


# ---------------------------------------------------------------- migrasi
OLD_DDL = """
CREATE TABLE ingredients (id INTEGER PRIMARY KEY, code VARCHAR(64), name VARCHAR(100), dataset_version VARCHAR(16) DEFAULT 'LEGACY', is_active BOOLEAN DEFAULT 0);
CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(100), email VARCHAR(120), password_hash VARCHAR(255), role VARCHAR(20), is_active BOOLEAN DEFAULT 1, token_version INTEGER DEFAULT 0, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE prices (
  id INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL, region_id INTEGER,
  price NUMERIC(12,2) NOT NULL, unit VARCHAR(20) NOT NULL DEFAULT 'kg',
  recorded_date DATE NOT NULL, source_type VARCHAR(8) NOT NULL, source VARCHAR(150) NOT NULL,
  status VARCHAR(8) NOT NULL DEFAULT 'pending', created_by INTEGER,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, package_size DECIMAL(10,3),
  package_unit VARCHAR(20), price_basis VARCHAR(16), data_status VARCHAR(24),
  source_url VARCHAR(255), wilayah_administratif VARCHAR(120), wilayah_operasional VARCHAR(24),
  basis_harga VARCHAR(16), eligibility_harga VARCHAR(32),
  dataset_version VARCHAR(16) NOT NULL DEFAULT 'LEGACY'
);
CREATE TABLE scraped_prices (
  id INTEGER PRIMARY KEY, tanggal DATE NOT NULL, wilayah VARCHAR(60) NOT NULL,
  komoditas VARCHAR(160) NOT NULL, satuan VARCHAR(40) NOT NULL, harga NUMERIC(12,2) NOT NULL,
  source VARCHAR(150) NOT NULL DEFAULT 'SISKAPERBAPO Jatim', source_url VARCHAR(255),
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO ingredients VALUES (1, 'BP0001', 'Beras giling', 'FINAL_5B311', 1);
INSERT INTO prices (id, ingredient_id, price, unit, recorded_date, source_type, source, status, data_status, dataset_version)
  VALUES (1, 1, 13175, 'kg', '2026-12-19', 'manual', 'SISKAPERBAPO', 'approved', 'reviewed', 'FINAL_5B311');
INSERT INTO scraped_prices (id, tanggal, wilayah, komoditas, satuan, harga, source)
  VALUES (1, '2026-12-21', 'Kabupaten Madiun', 'Susu Bubuk 400 gr', '400 gr/dos', 44000, 'SISKAPERBAPO Jatim');
"""


def test_migrasi_additive_idempoten_dan_backfill(tmp_path):
    path = tmp_path / "lama.db"
    old = create_engine(f"sqlite:///{path}")
    with old.begin() as conn:
        for stmt in OLD_DDL.strip().split(";"):
            if stmt.strip():
                conn.exec_driver_sql(stmt)
    old.dispose()
    url = f"sqlite:///{path}"

    dry = mig.migrate(url, apply=False)
    assert "source_name" in dry["prices_columns_to_add"]
    assert set(dry["tables_to_create"]) == {
        "market_vendors", "market_menus", "market_price_observations",
        "market_price_status_history",
    }
    # dry-run tidak mengubah schema
    eng = create_engine(url)
    assert "source_name" not in {c["name"] for c in inspect(eng).get_columns("prices")}

    first = mig.migrate(url, apply=True)
    assert first["prices_columns_to_add"]
    cols = {c["name"] for c in inspect(eng).get_columns("prices")}
    assert {"source_name", "source_date", "normalized_price", "verification_status",
            "expires_at", "is_active", "import_key"} <= cols
    assert {"normalized_price", "normalized_unit", "verification_status"} <= {
        c["name"] for c in inspect(eng).get_columns("scraped_prices")
    }
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT price, status, verification_status, normalized_price, normalized_unit, "
            "source_date, expires_at, is_active FROM prices WHERE id=1"
        )).fetchone()
        assert float(row[0]) == 13175 and row[1] == "approved"  # data lama utuh
        assert row[2] == "REVIEWED"
        assert float(row[3]) == 13175 and row[4] == "kg"
        assert str(row[5]) == "2026-12-19"
        assert str(row[6]) == "2027-03-19"  # 90 hari
        assert row[7] == 1
        sc = conn.execute(text(
            "SELECT harga, verification_status, normalized_price, normalized_unit, "
            "expires_at FROM scraped_prices WHERE id=1"
        )).fetchone()
        assert float(sc[0]) == 44000 and sc[1] == "UNVERIFIED"
        assert float(sc[2]) == 110000.0 and sc[3] == "kg"
        assert str(sc[4]) == "2027-03-21"

    second = mig.migrate(url, apply=True)
    assert second["prices_columns_to_add"] == []
    assert second["tables_to_create"] == []
    with eng.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM prices")).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM scraped_prices")).scalar() == 1


# ---------------------------------------------------------------- impor
def test_import_idempoten_duplikat_dan_hanya_warung_makan(db):
    ing_rows = [
        {"tanggal": "2026-12-21", "wilayah": "Kabupaten Madiun",
         "komoditas": "Beras Medium", "satuan": "kg", "harga": "13175",
         "source_name": "SISKAPERBAPO Jatim", "source_url": "https://x",
         "source_type": "OFFICIAL_PORTAL_SCRAPER"},
        {"tanggal": "2026-12-21", "wilayah": "Kabupaten Madiun",
         "komoditas": "Beras Medium", "satuan": "kg", "harga": "13175",
         "source_name": "SISKAPERBAPO Jatim", "source_url": "https://x",
         "source_type": "OFFICIAL_PORTAL_SCRAPER"},
        {"tanggal": "2026-12-21", "wilayah": "Kabupaten Madiun",
         "komoditas": "Garam Bata", "satuan": "Buah", "harga": "1000",
         "source_name": "SISKAPERBAPO Jatim", "source_type": "OFFICIAL_PORTAL_SCRAPER"},
    ]
    s1 = imp.import_ingredient_price_rows(db, ing_rows)
    assert s1["inserted"] == 2 and s1["skipped"] == 1 and s1["unnormalized"] == 1
    s2 = imp.import_ingredient_price_rows(db, ing_rows)
    assert s2["inserted"] == 0 and s2["skipped"] == 3
    assert db.query(ScrapedPrice).count() == 2
    garam = db.query(ScrapedPrice).filter_by(komoditas="Garam Bata").one()
    assert garam.normalized_price is None and garam.verification_status == "UNVERIFIED"
    assert float(garam.harga) == 1000

    base = {
        "vendor_name": "Warung Uji", "vendor_type": "WARUNG_MAKAN",
        "kabupaten_kota": "Kabupaten Madiun", "location": "Jl. Uji, Madiun",
        "source_name": "MenuKuliner.net", "source_url": "https://contoh/warung",
        "source_type": "PUBLIC_WEB_AGGREGATOR", "source_date": "2026-12-15",
        "notes": "uji",
    }
    ready = [
        {**base, "menu_name": "Nasi Pecel", "menu_category": "MAKANAN_LENGKAP",
         "menu_form": "PAKET_LENGKAP", "price": "6500", "unit": "porsi"},
        {**base, "menu_name": "Nasi Pecel", "menu_category": "MAKANAN_LENGKAP",
         "menu_form": "PAKET_LENGKAP", "price": "6500", "unit": "porsi"},
        {**base, "menu_name": "Es Teh", "menu_category": "MINUMAN",
         "menu_form": "KOMPONEN_TUNGGAL", "price": "3000", "unit": "gelas"},
        {**base, "vendor_name": "Katering Ditolak", "vendor_type": "KATERING",
         "menu_name": "Nasi Box", "menu_category": "MAKANAN_LENGKAP",
         "menu_form": "PAKET_LENGKAP", "price": "20000", "unit": "porsi"},
    ]
    r1 = imp.import_ready_to_eat_rows(db, ready)
    assert r1["vendors_created"] == 1 and r1["menus_created"] == 2
    assert r1["observations_created"] == 2 and r1["skipped"] == 1
    assert any("hanya WARUNG_MAKAN" in e for e in r1["errors"])
    r2 = imp.import_ready_to_eat_rows(db, ready)
    assert r2["vendors_created"] == 0 and r2["menus_created"] == 0
    assert r2["observations_created"] == 0 and r2["skipped"] == 3
    assert db.query(MarketVendor).count() == 1
    assert db.query(MarketMenu).count() == 2
    assert db.query(MarketPriceObservation).count() == 2
    obs = db.query(MarketPriceObservation).join(MarketMenu).filter(
        MarketMenu.vendor_menu_name == "Nasi Pecel"
    ).one()
    assert obs.verification_status == "UNVERIFIED"  # tidak VERIFIED otomatis
    assert obs.normalized_price == Decimal("6500") and obs.normalized_unit == "porsi"
    assert obs.expires_at == date(2026, 12, 15) + timedelta(days=90)
    assert db.query(MarketPriceStatusHistory).count() == 2


# ---------------------------------------------------------------- API & RBAC
def test_api_admin_crud_rbac_riwayat_dan_soft_delete(db):
    from app.main import app

    region, beras, admin, user, petugas, resep = _seed(db)
    admin_h = {"Authorization": f"Bearer {_token(admin)}"}
    user_h = {"Authorization": f"Bearer {_token(user)}"}
    petugas_h = {"Authorization": f"Bearer {_token(petugas)}"}

    with TestClient(app) as client:
        # RBAC
        assert client.get("/api/v1/admin/market-observations").status_code == 401
        for h in (user_h, petugas_h):
            assert client.get("/api/v1/admin/market-observations", headers=h).status_code == 403
            assert client.post("/api/v1/admin/prices", headers=h, json={
                "ingredient_id": beras.id, "price": 15000, "unit": "kg", "source": "uji"
            }).status_code == 403

        # Vendor -> menu -> observasi
        v = client.post("/api/v1/admin/market-vendors", headers=admin_h, json={
            "vendor_name": "Warung Pecel Uji", "vendor_type": "WARUNG_MAKAN",
            "kabupaten_kota": "Kabupaten Madiun", "location": "Caruban",
            "source_name": "MenuKuliner.net", "source_url": "https://contoh/warung",
            "source_type": "PUBLIC_WEB_AGGREGATOR", "source_date": "2026-12-15",
        })
        assert v.status_code == 201, v.text
        vendor_id = v.json()["id"]
        dupe = client.post("/api/v1/admin/market-vendors", headers=admin_h, json={
            "vendor_name": "Warung Pecel Uji", "vendor_type": "WARUNG_MAKAN",
            "location": "Caruban", "source_name": "MenuKuliner.net",
            "source_type": "PUBLIC_WEB_AGGREGATOR",
        })
        assert dupe.status_code == 409
        bad_vendor = client.post("/api/v1/admin/market-vendors", headers=admin_h, json={
            "vendor_name": "Kantin Uji", "vendor_type": "KANTIN_SEKOLAH",
            "source_name": "MenuKuliner.net", "source_type": "PUBLIC_WEB_AGGREGATOR",
        })
        assert bad_vendor.status_code == 422

        m = client.post("/api/v1/admin/market-menus", headers=admin_h, json={
            "vendor_id": vendor_id, "vendor_menu_name": "Nasi Pecel",
            "menu_category": "MAKANAN_LENGKAP", "menu_form": "PAKET_LENGKAP",
            "serving_description": "1 porsi nasi pecel", "source_name": "MenuKuliner.net",
            "source_type": "PUBLIC_WEB_AGGREGATOR", "source_date": "2026-12-15",
        })
        assert m.status_code == 201, m.text
        menu_id = m.json()["id"]
        assert client.post("/api/v1/admin/market-menus", headers=admin_h, json={
            "vendor_id": vendor_id, "vendor_menu_name": "Nasi Pecel",
            "menu_category": "MAKANAN_LENGKAP", "source_name": "MenuKuliner.net",
            "source_type": "PUBLIC_WEB_AGGREGATOR",
        }).status_code == 409
        assert client.post("/api/v1/admin/market-menus", headers=admin_h, json={
            "vendor_id": vendor_id, "vendor_menu_name": "Menu Kategori Salah",
            "menu_category": "PAKET_SEBAGIAN", "source_name": "MenuKuliner.net",
            "source_type": "PUBLIC_WEB_AGGREGATOR",
        }).status_code == 422

        before_price_count = db.query(Price).count()
        o = client.post("/api/v1/admin/market-observations", headers=admin_h, json={
            "market_menu_id": menu_id, "observed_price_idr": 9000,
            "original_unit": "porsi", "source_name": "MenuKuliner.net",
            "source_url": "https://contoh/warung", "source_type": "PUBLIC_WEB_AGGREGATOR",
            "source_date": "2026-12-15", "location": "Carabn",
        })
        assert o.status_code == 201, o.text
        body = o.json()
        obs_id = body["id"]
        assert body["normalized_price"] == 9000 and body["normalized_unit"] == "porsi"
        assert body["verification_status"] == "UNVERIFIED"
        assert body["expires_at"] == "2027-03-15"  # 15 Des + 90 hari
        assert body["vendor_type"] == "WARUNG_MAKAN"
        # domain harga siap santap tidak menambah baris prices
        assert db.query(Price).count() == before_price_count
        assert client.post("/api/v1/admin/market-observations", headers=admin_h, json={
            "market_menu_id": menu_id, "observed_price_idr": 9000,
            "original_unit": "gram", "source_name": "MenuKuliner.net",
            "source_type": "PUBLIC_WEB_AGGREGATOR",
        }).status_code == 422  # tidak boleh per 100 g

        # Edit harga + status -> histori bertambah
        p = client.patch(f"/api/v1/admin/market-observations/{obs_id}", headers=admin_h,
                         json={"observed_price_idr": 10000, "verification_status": "REVIEWED",
                               "reason": "cek ulang"})
        assert p.status_code == 200, p.text
        assert p.json()["observed_price_idr"] == 10000
        assert p.json()["verification_status"] == "REVIEWED"
        hist = client.get(f"/api/v1/admin/market-observations/{obs_id}/history",
                          headers=admin_h).json()
        assert [(h["from_status"], h["to_status"]) for h in hist] == [
            (None, "UNVERIFIED"), ("UNVERIFIED", "REVIEWED")]

        # Soft delete -> REJECTED, baris tetap ada
        assert client.delete(f"/api/v1/admin/market-observations/{obs_id}",
                             headers=admin_h).status_code == 204
        assert db.get(MarketPriceObservation, obs_id).verification_status == "REJECTED"
        assert len(client.get(f"/api/v1/admin/market-observations/{obs_id}/history",
                              headers=admin_h).json()) == 3

        # Harga bahan: normalisasi paket, edit tidak konversi ganda, tolak approve tak terkonversi
        pr = client.post("/api/v1/admin/prices", headers=admin_h, json={
            "ingredient_id": beras.id, "price": 40000, "unit": "400 gr/dos",
            "source": "uji paket", "source_name": "Uji Paket",
            "source_type": "manual", "source_date": "2026-12-20",
        })
        assert pr.status_code == 201, pr.text
        pjson = pr.json()
        pid = pjson["id"]
        assert pjson["original_price"] == 40000 and pjson["original_unit"] == "400 gr/dos"
        assert pjson["normalized_price"] == 100000 and pjson["normalized_unit"] == "kg"
        assert pjson["price"] == 100000 and pjson["unit"] == "kg"
        assert pjson["verification_status"] == "UNVERIFIED" and pjson["status"] == "pending"
        assert pjson["expires_at"] == "2027-03-20"
        # Edit form mengirim nilai tersimpan yang sama -> tidak boleh konversi ganda
        same = client.patch(f"/api/v1/admin/prices/{pid}", headers=admin_h, json={
            "price": 100000, "unit": "kg", "source_name": "Uji Paket Diubah",
        })
        assert same.status_code == 200, same.text
        assert same.json()["normalized_price"] == 100000
        assert same.json()["original_unit"] == "400 gr/dos"
        assert same.json()["original_price"] == 40000

        # Satuan tak terkonversi: simpan harga asli, tidak boleh approve
        un = client.post("/api/v1/admin/prices", headers=admin_h, json={
            "ingredient_id": beras.id, "price": 2000, "unit": "ikat",
            "source": "uji ikat", "source_type": "manual",
        })
        assert un.status_code == 201, un.text
        uj = un.json()
        assert uj["normalized_price"] is None and uj["price"] == 2000 and uj["unit"] == "ikat"
        assert uj["verification_status"] == "UNVERIFIED"
        nope = client.post(f"/api/v1/admin/prices/{uj['id']}/verify", headers=admin_h,
                           json={"status": "approved"})
        assert nope.status_code == 422

        # Verifikasi eksplisit: default REVIEWED (bukan VERIFIED otomatis)
        ok = client.post(f"/api/v1/admin/prices/{pid}/verify", headers=admin_h,
                         json={"status": "approved", "verification_status": "REVIEWED"})
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == "approved"
        assert ok.json()["verification_status"] == "REVIEWED"
        ver = client.post(f"/api/v1/admin/prices/{pid}/verify", headers=admin_h,
                          json={"status": "approved", "verification_status": "VERIFIED"})
        assert ver.json()["verification_status"] == "VERIFIED"

        # Nonaktifkan prices: baris tetap, is_active False
        assert client.delete(f"/api/v1/admin/prices/{pid}", headers=admin_h).status_code == 204
        row = db.get(Price, pid)
        assert row is not None and row.is_active is False
        assert row.status.value == "rejected"
        assert client.delete(f"/api/v1/admin/prices/{uj['id']}", headers=admin_h).status_code == 204
        assert db.get(Price, uj["id"]) is not None


def test_expiry_menjadi_effective_expired_tanpa_menghapus(db):
    from app.main import app

    region, beras, admin, *_ = _seed(db)
    admin_h = {"Authorization": f"Bearer {_token(admin)}"}
    old = (date.today() - timedelta(days=120)).isoformat()
    with TestClient(app) as client:
        pr = client.post("/api/v1/admin/prices", headers=admin_h, json={
            "ingredient_id": beras.id, "price": 12000, "unit": "kg",
            "source": "uji kedaluwarsa", "source_date": old,
            "verification_status": "REVIEWED",
        })
        assert pr.status_code == 201, pr.text
        body = pr.json()
        assert body["effective_status"] == "EXPIRED"
        assert body["verification_status"] == "REVIEWED"
        # baris tetap ada dan dapat diubah statusnya eksplisit -> histori
        upd = client.patch(f"/api/v1/admin/prices/{body['id']}", headers=admin_h,
                           json={"verification_status": "EXPIRED"})
        assert upd.status_code == 200
        assert upd.json()["verification_status"] == "EXPIRED"
        assert db.get(Price, body["id"]) is not None


def test_harga_siap_santap_tidak_mengubah_biaya_resep_snapshot_saw_ggl(db, monkeypatch):
    from app.main import app
    from app.services import engine_data

    region, beras, admin, *_ = _seed(db)
    admin_h = {"Authorization": f"Bearer {_token(admin)}"}
    monkeypatch.setattr(engine_data, "hitung_gizi_semua_menu", lambda _db: 1)
    with TestClient(app) as client:
        v = client.post("/api/v1/admin/market-vendors", headers=admin_h, json={
            "vendor_name": "Warung Uji Snapshot", "vendor_type": "WARUNG_MAKAN",
            "source_name": "MenuKuliner.net", "source_type": "PUBLIC_WEB_AGGREGATOR",
        }).json()
        m = client.post("/api/v1/admin/market-menus", headers=admin_h, json={
            "vendor_id": v["id"], "vendor_menu_name": "Nasi Pecel Uji",
            "menu_category": "MAKANAN_LENGKAP", "source_name": "MenuKuliner.net",
            "source_type": "PUBLIC_WEB_AGGREGATOR",
        }).json()
        before = engine_data.bangun_snapshot(db)
        biaya_sebelum = {k: m["biaya"] for k, m in before["menu"].items()}
        harga_sebelum = before["bahan"][beras.id]["harga_per_kg"]
        obs = client.post("/api/v1/admin/market-observations", headers=admin_h, json={
            "market_menu_id": m["id"], "observed_price_idr": 12500,
            "original_unit": "porsi", "source_name": "MenuKuliner.net",
            "source_type": "PUBLIC_WEB_AGGREGATOR", "source_date": "2026-12-15",
            "verification_status": "VERIFIED",
        })
        assert obs.status_code == 201, obs.text
        after = engine_data.bangun_snapshot(db)
        biaya_sesudah = {k: m["biaya"] for k, m in after["menu"].items()}
        harga_sesudah = after["bahan"][beras.id]["harga_per_kg"]
        assert biaya_sebelum == biaya_sesudah  # biaya resep tidak berubah
        assert harga_sebelum == harga_sesudah  # mesin tidak membaca market_*
        assert before["bobot"] == after["bobot"]
        # Harga RTE tidak menulis ke tabel prices
        assert db.query(Price).filter(Price.ingredient_id == beras.id).count() == 1
        # Harga bahan yang hanya pending/UNVERIFIED juga tidak mengubah snapshot
        client.post("/api/v1/admin/prices", headers=admin_h, json={
            "ingredient_id": beras.id, "price": 99999, "unit": "kg",
            "source": "uji belum disetujui", "source_type": "manual",
        })
        after2 = engine_data.bangun_snapshot(db)
        assert {k: m["biaya"] for k, m in after2["menu"].items()} == biaya_sebelum
        assert after2["bahan"][beras.id]["harga_per_kg"] == harga_sebelum


def test_verifikasi_scraped_paket_dinormalisasi_ke_kg(db):
    region, beras, admin, *_ = _seed(db)
    from app.services import scraped_price_verification as v

    row = ScrapedPrice(
        tanggal=date(2026, 12, 21), wilayah="Kabupaten Madiun",
        komoditas="Susu Bubuk 400 gr", satuan="400 gr/dos", harga=Decimal("44000"),
        source="SISKAPERBAPO Jatim", status=enums.PriceStatus.PENDING,
    )
    db.add(row)
    db.commit()
    outcome = v.verify_scraped_price(
        db, row, status=enums.PriceStatus.APPROVED, ingredient_id=beras.id,
        note=None, admin=admin,
    )
    assert outcome.used_for_engine is True
    price = db.get(Price, outcome.price_id)
    assert float(price.price) == 110000.0 and price.unit == "kg"
    assert price.original_unit == "400 gr/dos"
    assert price.verification_status == "REVIEWED"
    assert price.normalized_unit == "kg"
    assert row.verification_status == "REVIEWED"
    assert row.normalized_unit == "kg"
