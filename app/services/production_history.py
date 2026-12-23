"""Jejak perubahan observasi produksi (append-only).

Fungsi di sini **tidak melakukan commit**. Pemanggil wajib menulis perubahan
record dan baris riwayat dalam satu transaksi yang sama, supaya tidak pernah
ada nilai berubah tanpa jejak (atau jejak tanpa perubahan).

Tidak memakai database trigger: logika tetap di aplikasi agar dapat diuji dan
portabel ke TiDB.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.catalog import LocalProductionHistory, LocalProductionRecord

#: Identitas observasi yang disalin ke riwayat supaya tetap terbaca setelah
#: record utama dihapus.
SNAPSHOT = ('commodity_name', 'region_name', 'period_year', 'period_month',
            'data_kind', 'unit')

#: Kolom yang boleh berubah dan karenanya dicatat.
KOLOM_UBAH = ('value', 'unit', 'commodity_name', 'region_name', 'period_year',
              'period_month', 'data_kind', 'mapping_status', 'ingredient_id',
              'data_status', 'estimation_method', 'source_institution',
              'source_url', 'source_document_id')


def _jsonable(nilai):
    if isinstance(nilai, Decimal):
        return float(nilai)
    if nilai is None or isinstance(nilai, (str, int, float, bool)):
        return nilai
    return str(nilai)


def _snapshot(record: LocalProductionRecord) -> dict:
    return {k: getattr(record, k) for k in SNAPSHOT}


def _tambah(db: Session, record, action: str, *, old_value=None, new_value=None,
            old_unit=None, new_unit=None, changes: dict | None = None,
            change_source: str | None = 'importer',
            changed_by: int | None = None) -> LocalProductionHistory:
    baris = LocalProductionHistory(
        record_id=record.id,
        dedupe_key=record.dedupe_key,
        action=action,
        old_value=old_value,
        new_value=new_value,
        old_unit=old_unit,
        new_unit=new_unit,
        changed_fields={k: [_jsonable(o), _jsonable(n)]
                        for k, (o, n) in (changes or {}).items()},
        change_source=change_source,
        changed_by=changed_by,
        **_snapshot(record),
    )
    db.add(baris)
    return baris


def catat_create(db: Session, record: LocalProductionRecord, *,
                 change_source: str = 'importer',
                 changed_by: int | None = None) -> LocalProductionHistory:
    return _tambah(db, record, 'create', new_value=record.value,
                   new_unit=record.unit, change_source=change_source,
                   changed_by=changed_by)


def catat_update(db: Session, record: LocalProductionRecord, perubahan: dict, *,
                 change_source: str = 'importer',
                 changed_by: int | None = None,
                 terapkan: bool = True) -> LocalProductionHistory | None:
    """Catat perubahan. ``perubahan`` = {kolom: (nilai_lama, nilai_baru)}."""
    ubah = {k: v for k, v in (perubahan or {}).items() if k in KOLOM_UBAH}
    if not ubah:
        return None
    lama_val, baru_val = ubah.get('value', (None, None))
    lama_unit, baru_unit = ubah.get('unit', (None, None))
    baris = _tambah(db, record, 'update',
                    old_value=lama_val if 'value' in ubah else None,
                    new_value=baru_val if 'value' in ubah else None,
                    old_unit=lama_unit if 'unit' in ubah else None,
                    new_unit=baru_unit if 'unit' in ubah else None,
                    changes=ubah, change_source=change_source,
                    changed_by=changed_by)
    if terapkan:
        for k, (_lama, baru) in ubah.items():
            setattr(record, k, baru)
    return baris


def catat_delete(db: Session, record: LocalProductionRecord, *,
                 change_source: str = 'importer',
                 changed_by: int | None = None) -> LocalProductionHistory:
    """Catat penghapusan lalu hapus record. Riwayat tetap tinggal.

    ``record_id`` menjadi NULL lewat `ON DELETE SET NULL`, tetapi `dedupe_key`
    dan salinan identitas observasi tetap tersimpan.
    """
    baris = _tambah(db, record, 'delete', old_value=record.value,
                    old_unit=record.unit, change_source=change_source,
                    changed_by=changed_by)
    db.delete(record)
    return baris
