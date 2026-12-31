"""Impor data operasional: langkah memasak & harga warung approved."""
from __future__ import annotations

import csv
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.db.session import Base
from app.models.catalog import Ingredient
from app.models.enums import PriceStatus
from app.models.price import Price, ScrapedPrice
from app.models.user import User, UserRole
from scripts import import_recipe_steps, import_warung_prices


def test_import_langkah_memasak(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'steps.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        from app.models.recipe import Recipe

        db.add(Recipe(code="UJI-1", name="Resep Uji", steps=[]))
        db.commit()
        rows = [{"kode_resep": "UJI-1", "langkah": "Cuci bahan|Masak hingga matang"}]
        hasil = import_recipe_steps.run(db, rows, apply=True)
        assert hasil["updated"] == 1 and not hasil["errors"]
        assert db.query(Recipe).filter_by(code="UJI-1").one().steps == [
            "Cuci bahan", "Masak hingga matang"
        ]
        assert import_recipe_steps.run(db, rows, apply=True)["unchanged"] == 1


def test_import_harga_warung_approved(tmp_path, monkeypatch):
    db_path = tmp_path / "warung.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(User(name="Admin", email="admin@example.test",
                    password_hash="x", role=UserRole.ADMIN, is_active=True))
        db.add(Ingredient(
            code="BP0001", name="Beras", category="Pokok", unit="kg",
            is_active=True, dataset_version="FINAL_5B311",
        ))
        db.commit()

    csv_path = tmp_path / "warung.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "tanggal", "wilayah", "nama_warung", "komoditas", "satuan",
            "harga", "kode_bahan", "source_url", "catatan",
        ])
        writer.writeheader()
        writer.writerow({
            "tanggal": "2026-12-31", "wilayah": "Kabupaten Madiun",
            "nama_warung": "Warung Uji", "komoditas": "Beras", "satuan": "kg",
            "harga": "13000", "kode_bahan": "BP0001", "source_url": "",
            "catatan": "Survei harga warung",
        })

    monkeypatch.setattr(sys, "argv", [
        "import_warung_prices.py", "--csv", str(csv_path), "--approved",
        "--apply", "--database-url", f"sqlite:///{db_path}",
    ])
    assert import_warung_prices.main() == 0

    with Session(engine) as db:
        scraped = db.query(ScrapedPrice).one()
        assert scraped.status == PriceStatus.APPROVED
        assert scraped.price_id is not None
        price = db.get(Price, scraped.price_id)
        assert price.status == PriceStatus.APPROVED
        assert float(price.price) == 13000
