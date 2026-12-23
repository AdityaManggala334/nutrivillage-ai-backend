"""Uji riwayat produksi: create/update/delete, rollback, dan ketahanan jejak."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import Table, create_engine, event, text
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db.session import Base  # noqa: E402
from app.models.catalog import (  # noqa: E402
    Ingredient, LocalProductionHistory, LocalProductionRecord, Region,
)
from app.models.user import User  # noqa: E402
from app.services import production_history as ph  # noqa: E402

TABEL = [Region, Ingredient, User, LocalProductionRecord, LocalProductionHistory]


@pytest.fixture()
def db():
    engine = create_engine('sqlite://')

    @event.listens_for(engine, 'connect')
    def _fk(dbapi, _rec):  # noqa: ANN001
        dbapi.execute('PRAGMA foreign_keys=ON')

    Base.metadata.create_all(
        engine, tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL])
    S = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with S() as s:
        yield s


def _record(**kw):
    dasar = dict(commodity_name='Alpukat', mapping_status='unmapped',
                 region_name='Kabupaten Madiun', period_year=2025,
                 period_month=None, data_kind='annual_production',
                 value=20548.0, unit='kuintal', dedupe_key='k1')
    dasar.update(kw)
    return LocalProductionRecord(**dasar)


def _riwayat(db):
    return db.query(LocalProductionHistory).order_by(LocalProductionHistory.id).all()


def test_create_tercatat(db):
    rec = _record()
    db.add(rec)
    db.flush()
    ph.catat_create(db, rec)
    db.commit()
    h = _riwayat(db)
    assert len(h) == 1
    assert h[0].action == 'create'
    assert h[0].dedupe_key == 'k1'
    assert float(h[0].new_value) == 20548.0


def test_update_mencatat_nilai_lama_dan_baru(db):
    rec = _record()
    db.add(rec)
    db.flush()
    ph.catat_create(db, rec)
    db.commit()

    ph.catat_update(db, rec, {'value': (20548.0, 21000.0)},
                    change_source='admin', changed_by=None)
    db.commit()

    h = _riwayat(db)[-1]
    assert h.action == 'update'
    assert float(h.old_value) == 20548.0
    assert float(h.new_value) == 21000.0
    assert h.changed_fields['value'] == [20548.0, 21000.0]
    assert float(rec.value) == 21000.0


def test_update_tanpa_perubahan_tidak_membuat_riwayat(db):
    rec = _record()
    db.add(rec)
    db.flush()
    ph.catat_create(db, rec)
    db.commit()
    assert ph.catat_update(db, rec, {}) is None
    db.commit()
    assert len(_riwayat(db)) == 1


def test_history_bertahan_setelah_record_dihapus(db):
    rec = _record()
    db.add(rec)
    db.flush()
    ph.catat_create(db, rec)
    db.commit()
    record_id = rec.id

    ph.catat_delete(db, rec, change_source='admin')
    db.commit()

    assert db.query(LocalProductionRecord).count() == 0
    h = _riwayat(db)
    assert [x.action for x in h] == ['create', 'delete']
    hapus = h[-1]
    assert hapus.record_id is None, 'FK SET NULL harus berlaku'
    # Informasi tetap terbaca walau record utama hilang.
    assert hapus.dedupe_key == 'k1'
    assert hapus.commodity_name == 'Alpukat'
    assert hapus.period_year == 2025
    assert float(hapus.old_value) == 20548.0
    assert record_id is not None


def test_rollback_transaksi_membatalkan_record_dan_riwayat(db):
    rec = _record(dedupe_key='k2')
    db.add(rec)
    db.flush()
    ph.catat_create(db, rec)
    db.rollback()

    assert db.query(LocalProductionRecord).count() == 0
    assert db.query(LocalProductionHistory).count() == 0


def test_rollback_update_mengembalikan_nilai(db):
    rec = _record(dedupe_key='k3')
    db.add(rec)
    db.flush()
    ph.catat_create(db, rec)
    db.commit()

    ph.catat_update(db, rec, {'value': (20548.0, 99999.0)})
    db.rollback()

    db.expire_all()
    lagi = db.query(LocalProductionRecord).filter_by(dedupe_key='k3').one()
    assert float(lagi.value) == 20548.0
    assert [x.action for x in _riwayat(db)] == ['create']


def test_riwayat_append_only_tidak_berubah(db):
    rec = _record(dedupe_key='k4')
    db.add(rec)
    db.flush()
    ph.catat_create(db, rec)
    db.commit()
    db.execute(text("UPDATE local_production_records SET value = 1"))
    db.commit()
    # Tidak ada jalur aplikasi yang mengubah baris riwayat; jumlah tetap.
    assert len(_riwayat(db)) == 1
