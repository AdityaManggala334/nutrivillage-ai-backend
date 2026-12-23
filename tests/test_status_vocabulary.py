"""Uji kosakata status kualitas data (Stage 5B.2A.2.1)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.models import enums  # noqa: E402
from app.services import nutrition_status as ns  # noqa: E402

KUALITAS = {
    "verified", "reviewed", "estimated", "unverified", "unknown", "not_available",
}


def test_status_kualitas_kanonik_tepat_enam():
    assert tuple(s.value for s in enums.DataStatus) == (
        "verified", "reviewed", "estimated", "unverified", "unknown",
        "not_available",
    )
    assert {s.value for s in enums.DataStatus} == KUALITAS
    assert len(list(enums.DataStatus)) == 6


def test_tidak_ada_status_kualitas_ketujuh():
    assert "not_applicable" not in {s.value for s in enums.DataStatus}
    assert "not_applicable" not in ns.STATUS


def test_unknown_dan_not_available_tetap_berbeda():
    assert enums.DataStatus.UNKNOWN.value == "unknown"
    assert enums.DataStatus.NOT_AVAILABLE.value == "not_available"
    assert enums.DataStatus.UNKNOWN is not enums.DataStatus.NOT_AVAILABLE
    assert ns.STATUS.index("unknown") != ns.STATUS.index("not_available")


def test_not_applicable_bukan_status_kanonik():
    assert "not_applicable" not in {s.value for s in enums.DataStatus}
    assert "not_applicable" not in ns.STATUS


def test_identity_status_terpisah_dari_status_kualitas():
    nilai = {s.value for s in enums.IdentityStatus}
    assert nilai == {"jelas", "ambigu", "belum_diketahui"}
    assert nilai.isdisjoint(KUALITAS)


def test_price_status_terpisah_dari_status_kualitas():
    assert {s.value for s in enums.PriceStatus} == {"pending", "approved", "rejected"}
    assert {s.value for s in enums.PriceStatus}.isdisjoint(KUALITAS)


def test_price_verification_status_terpisah_dari_status_kualitas():
    assert {s.value for s in enums.PriceVerificationStatus} == {"approved", "rejected"}
    assert {s.value for s in enums.PriceVerificationStatus}.isdisjoint(KUALITAS)


def test_status_data_nutrisi_terpisah_dari_status_kualitas():
    from app.schemas.recommendation import StatusDataNutrisi

    nilai = {s.value for s in StatusDataNutrisi}
    assert nilai == {"lengkap", "sebagian", "tidak_tersedia"}
    assert nilai.isdisjoint(KUALITAS)


def test_local_level_dan_seasonal_status_terpisah_dari_status_kualitas():
    lokal = {s.value for s in enums.LocalLevel}
    musim = {s.value for s in enums.SeasonalStatus}
    assert lokal == {"abundant", "available", "limited",
                     "not_available", "unknown"}
    assert musim == {"in_season", "shoulder", "off_season", "unknown"}
    # Kosakata kondisi ketersediaan tetap enum berbeda dari kualitas data.
    assert enums.LocalLevel is not enums.DataStatus
    assert enums.SeasonalStatus is not enums.DataStatus
    assert enums.SeasonalStatus.OFF_SEASON.value != \
        enums.DataStatus.NOT_AVAILABLE.value


def test_kondisi_bahan_terpisah_dari_status_kualitas():
    nilai = {s.value for s in enums.IngredientCondition}
    assert nilai.isdisjoint(KUALITAS)


def test_modul_dan_referensi_lama_tetap_dapat_diimpor():
    import app.models.price  # noqa: F401
    import app.models.catalog  # noqa: F401
    import app.schemas.master  # noqa: F401
    import app.schemas.recommendation  # noqa: F401

    assert ns.DataStatus is enums.DataStatus
    assert ns.STATUS == tuple(s.value for s in enums.DataStatus)
