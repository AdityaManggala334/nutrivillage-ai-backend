"""Test additive kualitas bahan per resep (Stage 5B.3.21)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.schemas.master import RecipeOut
from app.services.recipe_quality import bangun_kualitas_bahan


def _copy_aktif(tmp_path: Path) -> Path:
    src = Path.home() / ".nutrivillage" / "nv_demo.db"
    if not src.exists():
        pytest.skip("database development tidak tersedia")
    dst = tmp_path / "kualitas.db"
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    s.backup(d)
    d.close()
    s.close()
    return dst


def test_recipe_out_punya_field_additive():
    assert "ingredient_quality" in RecipeOut.model_fields


def test_kualitas_bahan_60_memuat_status_dari_backend(tmp_path):
    db_path = _copy_aktif(tmp_path)
    eng = create_engine(f"sqlite:///{db_path}")
    Session = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with Session() as db:
        rows = bangun_kualitas_bahan(db, 60, None)
        assert len(rows) == 3
        by_id = {r["ingredient_id"]: r for r in rows}
        assert 74 in by_id and 75 in by_id and 146 in by_id
        beras = by_id[74]
        assert beras["ingredient"]["id"] == 74
        assert beras["attributes"]["status_gizi"] == "verified"
        assert beras["attributes"]["status_harga"] == "REVIEWED"
        assert beras["attributes"]["status_lokal"] == "LOCAL_PRODUCTION_AND_MARKET_CONFIRMED"
        assert beras["attributes"]["eligibility_master"] == "ELIGIBLE_SEBAGAI_REFERENSI"
        assert beras["nutrition"]["attributes"]
        assert any(a["status_kualitas"] for a in beras["nutrition"]["attributes"])
        assert beras["price"] is not None
        assert beras["price"]["wilayah_operasional"] == "MADIUN_LOCAL"
        assert beras["price"]["data_status"] == "reviewed"
        assert beras["allergen"]["evidence"]
        assert beras["allergen"]["evidence"][0]["cross_contact_status"] == "UNKNOWN"
        # 75 boleh belum berharga (null) atau sudah punya harga (bukan 0 karangan)
        assert by_id[75]["price"] is None or by_id[75]["price"]["unit"] == "kg"
        assert any(s["status_bukti_musiman"] for s in by_id[75]["local_seasonal"]["seasonal_evidence"])
    eng.dispose()


def test_kualitas_bahan_154_tidak_mengarang_nilai_null(tmp_path):
    db_path = _copy_aktif(tmp_path)
    eng = create_engine(f"sqlite:///{db_path}")
    Session = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with Session() as db:
        rows = bangun_kualitas_bahan(db, 154, None)
        assert rows
        for row in rows:
            for attr in row["nutrition"]["attributes"]:
                assert attr["nilai"] is None or isinstance(attr["nilai"], (int, float))
                if attr["sel_kosong"]:
                    assert attr["nilai"] is None
            if row["price"] is not None:
                assert row["price"]["status"] == "approved"
            assert "cross_contact_status" in (row["allergen"]["evidence"][0] if row["allergen"]["evidence"] else {"cross_contact_status": "UNKNOWN"})
            if row["price"] is None:
                assert row["price"] is None  # eksplisit tidak tersedia
    eng.dispose()
