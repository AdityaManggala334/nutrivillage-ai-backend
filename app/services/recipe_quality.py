"""Detail kualitas data per bahan untuk halaman detail resep (additive).

Semua status/angka diambil apa adanya dari tabel final/snapshot backend; modul
ini tidak menghitung ulang status, tidak mengisi NULL menjadi nol, dan tidak
mengubah nilai gizi/harga/skor rekomendasi.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import (
    Ingredient,
    LocalAvailability,
    LocalProductionRecord,
    NutritionFact,
    SeasonalAvailability,
)
from app.models.enums import PriceStatus
from app.models.price import Price
from app.models.final_dataset import (
    AllergenFinalEvidence,
    FinalIngredientAttributes,
    NutritionAttributeStatus,
    SeasonalEvidence,
)
from app.models.recipe import RecipeIngredient


def _angka(nilai):
    if nilai is None:
        return None
    if isinstance(nilai, Decimal):
        return float(nilai)
    if isinstance(nilai, (int, float)):
        return nilai
    try:
        return float(nilai)
    except (TypeError, ValueError):
        return None


def _teks(nilai):
    if nilai is None:
        return None
    teks = str(nilai).strip()
    return teks or None


def _iso(nilai):
    if isinstance(nilai, (date, datetime)):
        return nilai.isoformat()
    return nilai


def _enum(nilai):
    return nilai.value if hasattr(nilai, "value") else nilai


def _attrs(row: FinalIngredientAttributes | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "nama_bahan_asli": row.nama_bahan_asli,
        "kelompok_bahan": row.kelompok_bahan,
        "subkelompok": row.subkelompok,
        "nama_latin_kandidat": row.nama_latin_kandidat,
        "status_nama_latin_kandidat": row.status_nama_latin_kandidat,
        "kondisi_bahan_kandidat": row.kondisi_bahan_kandidat,
        "status_kondisi_kandidat": row.status_kondisi_kandidat,
        "status_satuan": row.status_satuan,
        "canonical_decision": row.canonical_decision,
        "status_gizi": row.status_gizi,
        "status_alergen": row.status_alergen,
        "status_harga": row.status_harga,
        "status_lokal": row.status_lokal,
        "eligibility_master": row.eligibility_master,
        "catatan_kualitas": row.catatan_kualitas,
    }


def _nutrisi_attrs(rows: list[NutritionAttributeStatus]) -> list[dict]:
    return [
        {
            "nutrien": r.nutrien,
            "nilai": _angka(r.nilai),
            "sel_kosong": bool(r.sel_kosong),
            "status_kualitas": r.status_kualitas,
            "status_padanan": r.status_padanan,
            "status_sumber": r.status_sumber,
            "basis_nilai_gizi": r.basis_nilai_gizi,
            "karantina_5b33": bool(r.karantina_5b33),
            "eligibility_atribut": r.eligibility_atribut,
            "alasan": r.alasan,
            "dataset_version": r.dataset_version,
        }
        for r in rows
    ]


def _harga(row: Price | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": row.id,
        "price": _angka(row.price),
        "unit": row.unit,
        "recorded_date": _iso(row.recorded_date),
        "source_type": _enum(row.source_type),
        "source": row.source,
        "status": _enum(row.status),
        "data_status": row.data_status,
        "source_url": row.source_url,
        "package_size": _angka(row.package_size),
        "package_unit": row.package_unit,
        "price_basis": row.price_basis,
        "basis_harga": row.basis_harga,
        "eligibility_harga": row.eligibility_harga,
        "wilayah_administratif": row.wilayah_administratif,
        "wilayah_operasional": row.wilayah_operasional,
        "dataset_version": row.dataset_version,
    }


def _alergen_evidence(rows: list[AllergenFinalEvidence]) -> list[dict]:
    return [
        {
            "component_name": r.component_name,
            "component_status": r.component_status,
            "quality_status": r.quality_status,
            "status_verifikasi": r.status_verifikasi,
            "cross_contact_status": r.cross_contact_status,
            "not_guaranteed_free": r.not_guaranteed_free,
            "source": r.source,
            "catatan": r.catatan,
            "possible_allergens": r.possible_allergens,
            "dataset_version": r.dataset_version,
        }
        for r in rows
    ]


def _lokal_records(rows: list[LocalProductionRecord]) -> list[dict]:
    return [
        {
            "commodity_name": r.commodity_name,
            "mapping_status": r.mapping_status,
            "region_id": r.region_id,
            "region_name": r.region_name,
            "period_year": r.period_year,
            "period_month": r.period_month,
            "data_kind": r.data_kind,
            "value": _angka(r.value),
            "unit": r.unit,
            "source_institution": r.source_institution,
            "source_url": r.source_url,
            "source_document_id": r.source_document_id,
            "data_status": r.data_status,
            "estimation_method": r.estimation_method,
            "wilayah_operasional": r.wilayah_operasional,
            "source_observation_id": r.source_observation_id,
            "status_kualitas": r.status_kualitas,
            "catatan_final": r.catatan_final,
            "notes": r.notes,
        }
        for r in rows
    ]


def _musim_records(rows: list[SeasonalEvidence]) -> list[dict]:
    return [
        {
            "evidence_id": r.evidence_id,
            "nama_bahan": r.nama_bahan,
            "wilayah_operasional": r.wilayah_operasional,
            "status_bukti_musiman": r.status_bukti_musiman,
            "tingkat_kepastian": r.tingkat_kepastian,
            "komoditas_sumber": r.komoditas_sumber,
            "periode": r.periode,
            "jenis_bukti": r.jenis_bukti,
            "sumber_id": r.sumber_id,
            "source_url": r.source_url,
            "bukti": r.bukti,
            "keterbatasan": r.keterbatasan,
            "eligibility_musiman": r.eligibility_musiman,
            "catatan_final": r.catatan_final,
        }
        for r in rows
    ]


def bangun_kualitas_bahan(db: Session, recipe_id: int, menu: dict | None = None) -> list[dict]:
    """Susun daftar kualitas per bahan resep dari DB + metadata snapshot."""
    ri_rows = list(
        db.scalars(
            select(RecipeIngredient)
            .where(RecipeIngredient.recipe_id == recipe_id)
            .order_by(RecipeIngredient.id)
        )
    )
    if not ri_rows:
        return []
    ids = [r.ingredient_id for r in ri_rows if r.ingredient_id]
    komposisi = {
        k.get("ingredient_id"): k
        for k in ((menu or {}).get("komposisi") or [])
        if isinstance(k, dict)
    }
    ingredients = (
        {i.id: i for i in db.scalars(select(Ingredient).where(Ingredient.id.in_(ids)))}
        if ids else {}
    )
    attrs = (
        {
            a.ingredient_id: a
            for a in db.scalars(
                select(FinalIngredientAttributes).where(
                    FinalIngredientAttributes.ingredient_id.in_(ids)
                )
            )
        }
        if ids else {}
    )
    facts = (
        {
            n.ingredient_id: n
            for n in db.scalars(
                select(NutritionFact).where(NutritionFact.ingredient_id.in_(ids))
            )
        }
        if ids else {}
    )
    attr_status: dict[int, list[NutritionAttributeStatus]] = {}
    for r in db.scalars(
        select(NutritionAttributeStatus)
        .where(NutritionAttributeStatus.ingredient_id.in_(ids))
        .order_by(NutritionAttributeStatus.id)
    ):
        attr_status.setdefault(r.ingredient_id, []).append(r)
    allergen_rows: dict[int, list[AllergenFinalEvidence]] = {}
    for r in db.scalars(
        select(AllergenFinalEvidence)
        .where(AllergenFinalEvidence.ingredient_id.in_(ids))
        .order_by(AllergenFinalEvidence.id)
    ):
        allergen_rows.setdefault(r.ingredient_id, []).append(r)
    local_rows: dict[int, list[LocalProductionRecord]] = {}
    for r in db.scalars(
        select(LocalProductionRecord)
        .where(LocalProductionRecord.ingredient_id.in_(ids))
        .order_by(LocalProductionRecord.id)
    ):
        local_rows.setdefault(r.ingredient_id, []).append(r)
    seasonal_rows: dict[int, list[SeasonalEvidence]] = {}
    for r in db.scalars(
        select(SeasonalEvidence)
        .where(SeasonalEvidence.ingredient_id.in_(ids))
        .order_by(SeasonalEvidence.id)
    ):
        seasonal_rows.setdefault(r.ingredient_id, []).append(r)
    availability: dict[int, list[LocalAvailability]] = {}
    for r in db.scalars(
        select(LocalAvailability)
        .where(LocalAvailability.ingredient_id.in_(ids))
        .order_by(LocalAvailability.id)
    ):
        availability.setdefault(r.ingredient_id, []).append(r)
    season_months: dict[int, list[SeasonalAvailability]] = {}
    for r in db.scalars(
        select(SeasonalAvailability)
        .where(SeasonalAvailability.ingredient_id.in_(ids))
        .order_by(SeasonalAvailability.month)
    ):
        season_months.setdefault(r.ingredient_id, []).append(r)
    harga: dict[int, Price] = {}
    for p in db.scalars(
        select(Price)
        .where(Price.status == PriceStatus.APPROVED, Price.ingredient_id.in_(ids))
        .order_by(Price.recorded_date.desc(), Price.id.desc())
    ):
        harga.setdefault(p.ingredient_id, p)

    hasil: list[dict] = []
    for ri in ri_rows:
        iid = ri.ingredient_id
        ins = ingredients.get(iid)
        nz = facts.get(iid)
        attr = attrs.get(iid)
        comp = komposisi.get(iid) or {}
        nutrient_rows = attr_status.get(iid, [])
        hasil.append({
            "ingredient_id": iid,
            "name": ins.name if ins else (ri.name or comp.get("nama_bahan") or "Bahan"),
            "quantity": _angka(ri.quantity),
            "unit": ri.unit,
            "component": {
                "gram_per_porsi": comp.get("gram"),
                "konversi_volume_1_1": bool(comp.get("konversi_volume_1_1")),
                "cooking_method": _teks(ri.cooking_method),
                "data_status": _teks(ri.data_status),
            },
            "ingredient": {
                "id": ins.id if ins else None,
                "code": ins.code if ins else None,
                "name": ins.name if ins else None,
                "category": _enum(ins.category) if ins else None,
                "base_unit": ins.unit if ins else None,
                "condition": ins.condition if ins else None,
                "identity_status": ins.identity_status if ins else None,
                "data_status": ins.data_status if ins else None,
                "source_data": ins.source_data if ins else None,
                "is_local": bool(ins.is_local) if ins else None,
                "is_in_season": bool(ins.is_in_season) if ins else None,
                "allergens": list(ins.allergens or []) if ins else [],
                "dataset_version": ins.dataset_version if ins else None,
                "is_active": bool(ins.is_active) if ins else None,
            },
            "attributes": _attrs(attr),
            "nutrition": {
                "present": nz is not None,
                "data_status": nz.data_status if nz else None,
                "basis": nz.basis if nz else None,
                "condition": nz.condition if nz else None,
                "source": nz.source if nz else None,
                "estimation_method": nz.estimation_method if nz else None,
                "bdd_percent": _angka(nz.bdd_percent) if nz else None,
                "bdd_status": nz.bdd_status if nz else None,
                "status_kualitas_komposisi": nz.status_kualitas_komposisi if nz else None,
                "eligibility_komposisi": nz.eligibility_komposisi if nz else None,
                "karantina_5b33": bool(nz.karantina_5b33) if nz else False,
                "dataset_version": nz.dataset_version if nz else None,
                "attributes": _nutrisi_attrs(nutrient_rows),
            },
            "price": _harga(harga.get(iid)),
            "allergen": {
                "statements": list(ins.allergens or []) if ins else [],
                "evidence": _alergen_evidence(allergen_rows.get(iid, [])),
            },
            "local_seasonal": {
                "local_status": attr.status_lokal if attr else None,
                "local_meta": comp.get("ketersediaan_lokal") or {},
                "seasonal_meta": comp.get("ketersediaan_musim") or {},
                "local_availability": [
                    {
                        "level": _enum(x.level),
                        "source": x.source,
                        "data_status": x.data_status,
                        "region_id": x.region_id,
                    }
                    for x in availability.get(iid, [])
                ],
                "seasonal_months": [
                    {
                        "month": x.month,
                        "status": _enum(x.status),
                        "source": x.source,
                        "data_status": x.data_status,
                    }
                    for x in season_months.get(iid, [])
                ],
                "local_production_records": _lokal_records(local_rows.get(iid, [])),
                "seasonal_evidence": _musim_records(seasonal_rows.get(iid, [])),
            },
        })
    return hasil
