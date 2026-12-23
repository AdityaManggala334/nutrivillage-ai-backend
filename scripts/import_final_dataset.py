"""CLI importer DatasetV2 FINAL (Stage 5B.3.14) — default dry-run; --apply menulis."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.db.session import SessionLocal
from app.services.final_dataset_import import DATASET_DIR, preflight, run_import

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--folder', type=Path, default=DATASET_DIR); ap.add_argument('--apply', action='store_true'); ap.add_argument('--batch', default=None); a=ap.parse_args()
    if not a.apply:
        print(json.dumps(preflight(a.folder), ensure_ascii=False, indent=2)); return
    db=SessionLocal()
    try:
        res=run_import(db, a.folder, dry_run=False, batch_uuid=a.batch)
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    finally:
        db.close()
if __name__=='__main__': main()
