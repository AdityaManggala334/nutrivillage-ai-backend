"""Petakan foto menu yang sudah ada di ImageKit ke resep (additive).

Sumber: file ImageKit folder /nutrivillage/menu. Hanya dipetakan bila nama file
cocok dengan nama resep (legacy) atau padanan aktif yang sama.
"""
from __future__ import annotations
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
import app.models  # noqa: F401
from app.models.recipe import Recipe

BASE = "https://ik.imagekit.io/Jabrann334/nutrivillage/menu/"
MAP = {
    "menu-1794200334935-lauk_ayam_goreng_VaaGIyRNS.jpg": {
        "file_id": "6af1530fead997d09a12a319",
        "recipes": ["Ayam Goreng", "Ayam Ungkep Goreng Lengkuas"],
    },
    "menu-1794221253146-asem_sapi_madiun_XIxXIcUgo.jpg": {
        "file_id": "6af1a4c5ead997d09a3f5362",
        "recipes": ["Asem-Asem Daging Sapi Madiun"],
    },
    "menu-1794221419033-panggang_bumbu_rujak_pOQ61Skqq.jpg": {
        "file_id": "6af1a56bead997d09a42329b",
        "recipes": ["Ayam Panggang Bumbu Rujak Madiun", "Ayam Panggang Bumbu Rujak"],
    },
    "menu-1794221673960-gandu_Nk69T9NVu.jpg": {
        "file_id": "6af1a66aead997d09a46db5d",
        "recipes": ["Ayam Panggang Gandu"],
    },
}


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-url", required=True)
    args = ap.parse_args()
    with Session(create_engine(args.db_url)) as db:
        changed = []
        for file_name, info in MAP.items():
            url = BASE + file_name
            for name in info["recipes"]:
                r = db.scalar(select(Recipe).where(Recipe.name == name))
                if r is None:
                    continue
                if r.image_url == url:
                    continue
                r.image_url = url
                r.image_file_id = info["file_id"]
                r.image_alt = f"Foto {r.name}"
                changed.append((r.id, r.name))
        db.commit()
        print("changed", changed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
