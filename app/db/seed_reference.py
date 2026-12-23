"""Seed data acuan yang selalu dibutuhkan aplikasi.

- `regions` : daftar wilayah untuk dropdown & CRUD komoditas lokal.
- `system_config` : bobot skoring SAW untuk mesin rekomendasi.

Keduanya bukan data mock/katalog contoh; admin tidak menyediakan form untuk
mengelolanya, sehingga tetap disiapkan saat inisialisasi database.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Region, SystemConfig

REGIONS: list[dict] = [
    {"name": "Kabupaten Madiun", "province": "Jawa Timur"},
    {"name": "Kota Madiun", "province": "Jawa Timur"},
    {"name": "Luar Daerah", "province": "-"},
]

# SKPL: bobot skoring SAW (AHP) 40/30/15/15.
SYSTEM_CONFIG: list[tuple[str, float]] = [
    ("weight_nutrition", 0.400),
    ("weight_budget", 0.300),
    ("weight_seasonal", 0.150),
    ("weight_local", 0.150),
]


def seed_regions(db: Session) -> dict[str, Region]:
    result: dict[str, Region] = {}
    for item in REGIONS:
        row = db.query(Region).filter(Region.name == item["name"]).one_or_none()
        if row is None:
            row = Region(**item)
            db.add(row)
            db.flush()
        result[item["name"]] = row
    db.commit()
    return result


def seed_system_config(db: Session) -> None:
    for key, value in SYSTEM_CONFIG:
        exists = db.query(SystemConfig).filter(SystemConfig.config_key == key).one_or_none()
        if exists is None:
            db.add(SystemConfig(config_key=key, config_value=value))
    db.commit()


def seed_reference(db: Session) -> None:
    """Data acuan yang selalu dibutuhkan aplikasi (bukan konten contoh)."""
    seed_regions(db)
    seed_system_config(db)
    print("[seed] data acuan siap (wilayah + konfigurasi sistem/bobot SAW)")
