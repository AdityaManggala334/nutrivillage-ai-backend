"""Migrasi additive schema DatasetV2 FINAL (Stage 5B.3.14, SQLite).

Jalankan hanya pada salinan/backup atau setelah backup penuh + persetujuan.
Tidak menghapus data/tabel legacy; hanya menambah kolom/tabel dan membuat
nutrition_facts.bdd_percent nullable lewat rebuild SQLite.
"""
from __future__ import annotations
import argparse, sqlite3, sys
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateTable
from sqlalchemy.dialects import sqlite as sqlite_dialect

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.core.config import settings  # noqa: E402
from app.db.session import Base  # noqa: E402
from app.models import NutritionFact  # noqa: E402

COLUMNS = {
    'ingredients': [('dataset_version', "VARCHAR(16) NOT NULL DEFAULT 'LEGACY'"), ('is_active', 'BOOLEAN NOT NULL DEFAULT 0')],
    'recipes': [('dataset_version', "VARCHAR(16) NOT NULL DEFAULT 'LEGACY'"), ('is_active', 'BOOLEAN NOT NULL DEFAULT 0'),
                ('status_kualitas_resep_final', 'VARCHAR(16)'), ('eligibility_resep', 'VARCHAR(32)'),
                ('basis_porsi_status', 'VARCHAR(64)'), ('yield_status', 'VARCHAR(64)'),
                ('direct_serving_category', 'VARCHAR(48)'), ('source_recipe_final', 'VARCHAR(255)'), ('catatan_final', 'TEXT')],
    'recipe_ingredients': [('sumber_metode', 'VARCHAR(255)'), ('status_nutrisi_bahan', 'VARCHAR(16)'), ('dataset_version', "VARCHAR(16) NOT NULL DEFAULT 'LEGACY'")],
    'prices': [('source_url', 'VARCHAR(255)'), ('wilayah_administratif', 'VARCHAR(120)'), ('wilayah_operasional', 'VARCHAR(24)'),
               ('basis_harga', 'VARCHAR(16)'), ('eligibility_harga', 'VARCHAR(32)'), ('dataset_version', "VARCHAR(16) NOT NULL DEFAULT 'LEGACY'")],
    'local_production_records': [('wilayah_operasional', 'VARCHAR(24)'), ('source_observation_id', 'VARCHAR(32)'), ('id_bahan_kandidat', 'VARCHAR(160)'),
                                 ('status_kualitas', 'VARCHAR(16)'), ('catatan_final', 'TEXT')],
}

def path_db() -> Path:
    url = settings.database_url
    if not url.startswith('sqlite:///'):
        raise SystemExit('Script ini hanya untuk SQLite; database aktif bukan SQLite')
    return Path(url[len('sqlite:///'):])

def cols(con, table):
    return [r[1] for r in con.execute(f'pragma table_info("{table}")')]

def rebuild_nutrition_facts(con):
    if 'bdd_status' in cols(con, 'nutrition_facts') and con.execute("select \"notnull\" from pragma_table_info('nutrition_facts') where name='bdd_percent'").fetchone()[0] == 0:
        return False
    old_cols = cols(con, 'nutrition_facts')
    con.execute('PRAGMA foreign_keys=OFF')
    con.execute('ALTER TABLE nutrition_facts RENAME TO nutrition_facts_old')
    ddl = str(CreateTable(NutritionFact.__table__).compile(dialect=sqlite_dialect.dialect()))
    con.execute(ddl)
    new_cols = cols(con, 'nutrition_facts')
    common = [c for c in old_cols if c in new_cols]
    collist = ', '.join(f'"{c}"' for c in common)
    extra = []
    if 'dataset_version' in new_cols and 'dataset_version' not in common:
        extra = ['dataset_version']; collist += ', "dataset_version"'; selectlist = ', '.join(f'"{c}"' for c in common) + ", 'LEGACY'"
    else:
        selectlist = ', '.join(f'"{c}"' for c in common)
    con.execute(f'INSERT INTO nutrition_facts ({collist}) SELECT {selectlist} FROM nutrition_facts_old')
    con.execute('DROP TABLE nutrition_facts_old')
    con.execute('PRAGMA foreign_keys=ON')
    return True

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--apply', action='store_true'); a = ap.parse_args()
    p = path_db(); print('DB', p, 'exists', p.exists())
    con = sqlite3.connect(p)
    added = []
    for table, defs in COLUMNS.items():
        existing = cols(con, table)
        for name, typ in defs:
            if name not in existing:
                added.append((table, name))
                if a.apply: con.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {typ}')
    print('columns_to_add', len(added))
    if a.apply:
        con.commit()
        rebuilt = rebuild_nutrition_facts(con); con.commit()
        print('nutrition_facts_rebuilt', rebuilt)
        # create only missing tables via SQLAlchemy metadata
        engine = create_engine(settings.database_url)
        Base.metadata.create_all(bind=engine)
        con2 = sqlite3.connect(p)
        newtabs = [r[0] for r in con2.execute("select name from sqlite_master where type='table' and name in ('ingredient_id_map','recipe_id_map','final_ingredient_attributes','nutrition_attribute_status','allergen_final_evidence','seasonal_evidence','dataset_import_batches') order by name")]
        print('new_tables', newtabs)
        print('nutrition_facts_nullable_bdd', con2.execute("select \"notnull\" from pragma_table_info('nutrition_facts') where name='bdd_percent'").fetchone()[0] == 0)
        print('counts', {t: con2.execute(f'select count(*) from "{t}"').fetchone()[0] for t in newtabs})
        con2.close(); engine.dispose()
    else:
        print('dry-run only; use --apply')
    con.close()

if __name__ == '__main__':
    main()
