"""Uji scraper SISKAPERBAPO: parser, dedupe, retry, dan jadwal."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import Table, create_engine, func
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.session import Base
from app.models.catalog import Ingredient, NutritionFact, Region
from app.models.content import FoodSafetyInfo
from app.models.enums import IngredientCategory, PriceStatus, ScraperStatus
from app.models.price import (
    Price, PriceHistory, PriceVerification, ScrapedPrice, ScraperRun,
)
from app.models.recipe import (
    Recipe, RecipeIngredient, RecipeNutrition, recipe_food_safety,
)
from app.models.user import User, UserRole
from app.services import scraped_price_verification as verify
from app.services import siskaperbapo as sk

TABEL = [
    Region, Ingredient, NutritionFact, User, Price, PriceHistory,
    PriceVerification, ScrapedPrice, ScraperRun, Recipe, RecipeIngredient,
    RecipeNutrition, FoodSafetyInfo, recipe_food_safety,
]


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine, tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL]
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        yield session


SAMPLE_HTML = """
<table>
<tr><th>NO</th><th>NAMA BAHAN POKOK</th><th>SATUAN</th><th>KEMARIN</th><th>SEKARANG</th></tr>
<tr><td>01</td><td>BERAS</td><td></td><td>0</td><td>0</td><td></td><td></td></tr>
<tr><td></td><td>- Beras Premium</td><td>kg</td><td>14.975</td><td>14.975</td><td>0</td><td>0,00%</td></tr>
<tr><td></td><td>- Beras Medium</td><td>kg</td><td>13.175</td><td>0</td><td>-</td><td>-</td></tr>
<tr><td>08</td><td>GARAM BERYODIUM</td><td></td><td>0</td><td>0</td><td></td><td></td></tr>
<tr><td></td><td>- Bata</td><td>Buah</td><td>1.000</td><td>1.000</td><td>0</td><td>0,00%</td></tr>
<tr><td></td><td>- Halus</td><td>kg</td><td>11.250</td><td>11.250</td><td>0</td><td>0,00%</td></tr>
<tr><td></td><td>- Minyak Goreng Kemasan Premium</td><td>1 liter</td><td>22.000</td><td>22.000</td><td>0</td><td>0,00%</td></tr>
<tr><td></td><td>- Minyak Goreng Kemasan Premium</td><td>1 liter</td><td>22.000</td><td>22.000</td><td>0</td><td>0,00%</td></tr>
</table>
"""


def test_parser_ambil_semua_harga_positif_tanpa_duplikat():
    items = sk.parse_harga_html(SAMPLE_HTML)
    by_name = {i.komoditas: i for i in items}
    assert len(items) == 4
    assert by_name["Beras Premium"].harga == Decimal("14975")
    assert "Beras Medium" not in by_name  # harga 0 dilewati
    assert by_name["Garam Beryodium Bata"].satuan == "Buah"
    assert by_name["Garam Beryodium Halus"].harga == Decimal("11250")
    assert by_name["Minyak Goreng Kemasan Premium"].satuan == "1 liter"


def test_run_scrape_dua_kali_tidak_dobel(db, monkeypatch):
    data = {
        "madiunkab": [
            sk.ParsedPrice("Beras Premium", "kg", Decimal("14975")),
            sk.ParsedPrice("Gula Kristal Putih", "kg", Decimal("17000")),
        ],
        "madiunkota": [
            sk.ParsedPrice("Beras Premium", "kg", Decimal("14833")),
        ],
    }
    monkeypatch.setattr(sk, "_fetch_region_items", lambda _t, kode: data[kode])

    first = sk.run_scrape(db, tanggal=date(2026, 12, 21))
    assert first.status == ScraperStatus.SUCCESS
    assert first.per_region == {"Kabupaten Madiun": 2, "Kota Madiun": 1}
    assert first.inserted == 3 and first.updated == 0

    second = sk.run_scrape(db, tanggal=date(2026, 12, 21))
    assert second.status == ScraperStatus.SUCCESS
    assert second.inserted == 0 and second.updated == 0 and second.unchanged == 3
    assert db.query(ScrapedPrice).count() == 3
    assert (
        db.query(ScrapedPrice.tanggal, ScrapedPrice.wilayah, ScrapedPrice.komoditas, ScrapedPrice.satuan)
        .distinct()
        .count()
        == 3
    )
    runs = db.query(ScraperRun).order_by(ScraperRun.id).all()
    assert [r.status for r in runs] == [ScraperStatus.SUCCESS, ScraperStatus.SUCCESS]
    assert [r.items_count for r in runs] == [3, 3]


def test_gagal_diulang_tiga_kali_lalu_dicatat(db, monkeypatch):
    calls: list[str] = []

    def gagal(_tanggal, kode):
        calls.append(kode)
        raise RuntimeError("koneksi ditolak")

    monkeypatch.setattr(sk, "_fetch_region_items", gagal)
    monkeypatch.setattr(settings, "scraper_retry_delay_seconds", 0.0)
    monkeypatch.setattr(settings, "scraper_max_retries", 3)

    outcome = sk.run_scrape(db, tanggal=date(2026, 12, 21))
    assert outcome.status == ScraperStatus.FAILED
    assert outcome.items_count == 0
    # 2 wilayah x (1 percobaan awal + 3 kali ulang)
    assert len(calls) == 8
    run = db.query(ScraperRun).one()
    assert run.status == ScraperStatus.FAILED
    assert "3 kali ulang" in (run.error_message or "")
    assert db.query(func.count(ScrapedPrice.id)).scalar() == 0


def test_jadwal_default_dan_hitung_target():
    assert sk.parse_schedule_time("13:00") == (13, 0)
    assert sk.parse_schedule_time("07:05") == (7, 5)
    with pytest.raises(ValueError):
        sk.parse_schedule_time("25:00")
    with pytest.raises(ValueError):
        sk.parse_schedule_time("13.00")
    now = datetime(2026, 12, 21, 12, 30)
    assert sk.next_run_datetime(now, 13, 0) == datetime(2026, 12, 21, 13, 0)
    after = datetime(2026, 12, 21, 13, 0, 1)
    assert sk.next_run_datetime(after, 13, 0) == datetime(2026, 12, 22, 13, 0)


def _seed_bahan_dan_resep(db):
    region = Region(name="Kabupaten Madiun", province="Jawa Timur")
    beras = Ingredient(
        code="BP0001", name="Beras giling", category=IngredientCategory.POKOK,
        unit="kg", is_active=True, dataset_version="FINAL_5B311",
    )
    admin = User(
        name="Admin Uji", email="admin.uji@contoh.id", password_hash="x",
        role=UserRole.ADMIN,
    )
    db.add_all([region, beras, admin])
    db.flush()
    db.add(NutritionFact(
        ingredient_id=beras.id, calories=360, protein=7, carbs=79, fat=0.5,
        fiber=1, bdd_percent=100,
    ))
    resep = Recipe(name="Nasi Uji", servings=2, dataset_version="FINAL_5B311", is_active=True)
    db.add(resep)
    db.flush()
    db.add(RecipeIngredient(
        recipe_id=resep.id, ingredient_id=beras.id, name="Beras giling",
        quantity=100, unit="g",
    ))
    db.commit()
    return region, beras, admin, resep


def _scraped(db, **kw):
    dasar = dict(
        tanggal=date(2026, 12, 21), wilayah="Kabupaten Madiun",
        komoditas="Beras Medium", satuan="kg", harga=Decimal("13500"),
        source=sk.SOURCE_NAME, status=PriceStatus.PENDING,
    )
    dasar.update(kw)
    row = ScrapedPrice(**dasar)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_scrape_mengisi_saran_bahan_dan_reset_saat_harga_berubah(db, monkeypatch):
    _, beras, _, _ = _seed_bahan_dan_resep(db)
    harga = {"nilai": Decimal("13500")}

    def ambil(_tanggal, kode):
        if kode == "madiunkab":
            return [sk.ParsedPrice("Beras Medium", "kg", harga["nilai"])]
        return [sk.ParsedPrice("Beras Premium", "kg", Decimal("14975"))]

    monkeypatch.setattr(sk, "_fetch_region_items", ambil)
    sk.run_scrape(db, tanggal=date(2026, 12, 21))
    row = db.query(ScrapedPrice).filter_by(komoditas="Beras Medium").one()
    assert row.status == PriceStatus.PENDING
    assert row.ingredient_id == beras.id  # saran dari peta BP0001

    admin = db.query(User).one()
    outcome = verify.verify_scraped_price(
        db, row, status=PriceStatus.APPROVED, ingredient_id=beras.id,
        note=None, admin=admin,
    )
    assert outcome.used_for_engine is True
    assert row.status == PriceStatus.APPROVED and row.price_id is not None
    price = db.get(Price, row.price_id)
    assert price.status == PriceStatus.APPROVED
    assert price.data_status == "reviewed"
    assert price.wilayah_operasional == "MADIUN_LOCAL"
    resep = db.query(Recipe).one()
    assert float(resep.estimated_cost) == 675.0  # 100 g x 13.500/kg / 2 porsi

    # Harga berubah saat scraping ulang -> kembali pending, price_id dilepas.
    harga["nilai"] = Decimal("14000")
    sk.run_scrape(db, tanggal=date(2026, 12, 21))
    db.refresh(row)
    assert row.status == PriceStatus.PENDING
    assert row.price_id is None
    assert row.verified_by is None
    # Harga lama tetap approved sebagai histori sampai harga baru disetujui.
    assert db.get(Price, 1).status == PriceStatus.APPROVED


def test_approve_non_kg_dan_unmapped_tidak_masuk_engine(db):
    _, beras, admin, _ = _seed_bahan_dan_resep(db)
    row = _scraped(db, komoditas="Garam Beryodium Bata", satuan="Buah")
    out = verify.verify_scraped_price(
        db, row, status=PriceStatus.APPROVED, ingredient_id=beras.id,
        note=None, admin=admin,
    )
    assert out.used_for_engine is False
    assert row.status == PriceStatus.APPROVED
    assert db.query(Price).count() == 0
    assert "belum dipakai" in out.message

    row2 = _scraped(db, komoditas="Gas Elpiji", satuan="kg")
    out2 = verify.verify_scraped_price(
        db, row2, status=PriceStatus.APPROVED, ingredient_id=None,
        note=None, admin=admin,
    )
    assert out2.used_for_engine is False
    assert db.query(Price).count() == 0


def test_reject_mencabut_harga_dari_engine_dan_setujui_ulang_tidak_dobel(db):
    _, beras, admin, resep = _seed_bahan_dan_resep(db)
    row = _scraped(db)
    first = verify.verify_scraped_price(
        db, row, status=PriceStatus.APPROVED, ingredient_id=beras.id,
        note=None, admin=admin,
    )
    assert first.used_for_engine is True
    assert db.query(Price).count() == 1
    price_id = first.price_id

    rejected = verify.verify_scraped_price(
        db, row, status=PriceStatus.REJECTED, ingredient_id=beras.id,
        note="salah harga", admin=admin,
    )
    assert rejected.used_for_engine is False
    assert db.get(Price, price_id).status == PriceStatus.REJECTED
    db.refresh(resep)
    assert float(resep.estimated_cost) == 0.0

    approved_again = verify.verify_scraped_price(
        db, row, status=PriceStatus.APPROVED, ingredient_id=beras.id,
        note=None, admin=admin,
    )
    assert approved_again.used_for_engine is True
    assert approved_again.price_id == price_id
    assert db.query(Price).count() == 1
    db.refresh(resep)
    assert float(resep.estimated_cost) == 675.0
    history = db.query(PriceHistory).order_by(PriceHistory.id).all()
    assert [h.action for h in history] == ["new", "changed", "changed"]
    verifikasi = db.query(PriceVerification).order_by(PriceVerification.id).all()
    assert [v.status.value for v in verifikasi] == [
        "approved", "rejected", "approved",
    ]
    assert verifikasi[1].note == "salah harga"


def test_endpoint_verifikasi_khusus_admin(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.security import create_access_token
    from app.db.session import get_db
    from app.routers import market

    engine = create_engine(
        f"sqlite:///{tmp_path / 'verifikasi.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(
        engine, tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL]
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as seed:
        _, beras, admin, _ = _seed_bahan_dan_resep(seed)
        biasa = User(
            name="Pengguna Biasa", email="biasa@contoh.id",
            password_hash="x", role=UserRole.USER,
        )
        seed.add(biasa)
        row = _scraped(seed)
        seed.commit()
        admin_id, bisa_id, row_id, beras_id = (
            admin.id, biasa.id, row.id, beras.id,
        )
        admin_email = admin.email

    app_uji = FastAPI()
    app_uji.include_router(market.router, prefix="/api/v1")

    def sesi():
        with Session() as session:
            yield session

    app_uji.dependency_overrides[get_db] = sesi

    def token(user_id: int, role: UserRole, email: str):
        with Session() as session:
            user = session.get(User, user_id)
            assert user is not None
            return create_access_token(
                user_id=user.id, name=user.name, email=email,
                role=role.value, created_at=user.created_at,
                token_version=user.token_version,
            )

    admin_token = token(admin_id, UserRole.ADMIN, admin_email)
    user_token = token(bisa_id, UserRole.USER, "biasa@contoh.id")

    with TestClient(app_uji) as client:
        url = f"/api/v1/admin/scraped-prices/{row_id}/verify"
        anonim = client.post(url, json={"status": "approved"})
        assert anonim.status_code == 401
        bukan_admin = client.post(
            url, headers={"Authorization": f"Bearer {user_token}"},
            json={"status": "approved"},
        )
        assert bukan_admin.status_code == 403

        h = {"Authorization": f"Bearer {admin_token}"}
        invalid = client.post(url, headers=h, json={"status": "pending"})
        assert invalid.status_code == 422
        ok = client.post(
            url, headers=h,
            json={"status": "approved", "ingredient_id": beras_id},
        )
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["used_for_engine"] is True
        assert body["menus_recalculated"] == 1
        assert body["item"]["status"] == "approved"
        assert body["item"]["ingredient_name"] == "Beras giling"
        assert body["item"]["used_for_engine"] is True

        daftar = client.get("/api/v1/admin/scraped-prices", headers=h)
        assert daftar.status_code == 200
        assert any(i["id"] == beras_id for i in daftar.json()["ingredients"])
        assert daftar.json()["items"][0]["price_id"] == body["price_id"]
