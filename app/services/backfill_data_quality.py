"""Backfill metadata kualitas data secara konservatif (Stage 5B.2A.2.6).

Hanya mengisi kolom metadata (``data_status``, ``value_status``) dan menambah
baris bukti alergen dari daftar legacy yang benar-benar tersimpan. Tidak
mengubah nilai gizi, harga, resep, kuantitas, BDD, density, atau status
ketersediaan. Semua promosi status memakai bukti yang ada; baris lama tanpa
bukti tidak pernah dijadikan ``verified``/``reviewed``/``estimated``.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import (
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact,
    NutritionVariant, SeasonalAvailability,
)
from app.models.enums import AllergenStatus
from app.models.price import Price
from app.models.recipe import Recipe, RecipeIngredient
from app.services import nutrition_status as ns
from app.services.nutrition_core import token_alergen

#: Kolom numerik/identitas yang tidak boleh berubah oleh backfill.
KOLOM_TIDAK_BOLEH_BERUBAH = {
    'nutrition_facts': (
        'id', 'ingredient_id', *ns.NUTRIEN,
        'source', 'basis', 'condition', 'estimation_method', 'details',
    ),
    'ingredients': (
        'id', 'code', 'name', 'category', 'unit', 'description', 'image_url',
        'is_local', 'is_in_season', 'mbg_slot', 'allergens', 'condition',
        'identity_status', 'density_g_per_ml', 'source_data',
    ),
    'recipes': (
        'id', 'code', 'name', 'category', 'description', 'servings',
        'cooking_time_min', 'image_url', 'image_file_id', 'steps',
        'is_vegetarian', 'estimated_cost', 'tags', 'image_key', 'image_alt',
        'is_local', 'in_season', 'meal_kind', 'net_weight_g',
        'cooked_weight_g', 'portion_weight_g', 'cooking_method',
        'source_recipe', 'price_updated_at',
    ),
    'recipe_ingredients': (
        'id', 'recipe_id', 'ingredient_id', 'name', 'quantity', 'unit',
        'estimated_price', 'is_pantry', 'note', 'weight_gross_g',
        'weight_net_g', 'original_unit', 'cooking_method',
    ),
    'prices': (
        'id', 'ingredient_id', 'region_id', 'price', 'unit', 'package_size',
        'package_unit', 'price_basis', 'recorded_date', 'source_type',
        'source', 'status',
    ),
    'local_availability': (
        'id', 'ingredient_id', 'region_id', 'level', 'source',
    ),
    'seasonal_availability': (
        'id', 'ingredient_id', 'month', 'status', 'source',
    ),
}

_METADATA_TABEL = (
    'ingredients', 'nutrition_facts', 'nutrition_variants',
    'ingredient_allergens', 'recipes', 'recipe_ingredients', 'prices',
    'local_availability', 'seasonal_availability',
)


def _nilai_nutrien(obj) -> dict:
    return {k: getattr(obj, k, None) for k in ns.NUTRIEN}


def _susun_value_status(lama, nilai: dict, *, data_status=None,
                        source=None, estimation_method=None) -> tuple[dict | None, str | None]:
    """Gabungkan value_status lama + status konservatif untuk kunci kosong.

    - Nilai numerik (termasuk 0) tanpa entri -> ``unverified``.
    - Nilai NULL tanpa entri -> ``unknown``.
    - Entri lama dipertahankan; record ``data_status`` tidak menjadi fallback.
    """
    if lama is None or lama == {}:
        dasar: dict = {}
    elif isinstance(lama, dict):
        dasar = dict(lama)
    else:
        return None, 'value_status lama bukan objek JSON'
    gabungan = {}
    for k in ns.NUTRIEN:
        if k in dasar:
            gabungan[k] = dasar[k]
        else:
            gabungan[k] = {
                'status': 'unknown' if nilai.get(k) is None else 'unverified'
            }
    # Pertahankan kunci asing agar tidak menghapus data; validator akan menolak.
    for k, v in dasar.items():
        if k not in gabungan:
            gabungan[k] = v
    try:
        bersih = ns.validasi_value_status(
            gabungan, nilai, data_status=data_status, source=source,
            estimation_method=estimation_method)
    except ns.DataTidakValid as exc:
        return None, str(exc)
    return bersih, None


def _sama_value_status(a, b) -> bool:
    return a == b


def _token_legacy(allergens) -> list[str]:
    if not isinstance(allergens, list):
        return []
    token: list[str] = []
    for pernyataan in allergens:
        tokens, status = token_alergen(pernyataan)
        if status == 'belum_diketahui' and not tokens:
            continue
        for t in tokens:
            t = str(t).strip()[:40]
            if t and t not in token:
                token.append(t)
    return token


def _daftar_baris(session: Session, tabel: str) -> list:
    model = {
        'ingredients': Ingredient,
        'nutrition_facts': NutritionFact,
        'nutrition_variants': NutritionVariant,
        'ingredient_allergens': IngredientAllergen,
        'recipes': Recipe,
        'recipe_ingredients': RecipeIngredient,
        'prices': Price,
        'local_availability': LocalAvailability,
        'seasonal_availability': SeasonalAvailability,
    }[tabel]
    return list(session.scalars(select(model).order_by(model.id)))


def audit_data(session: Session) -> dict:
    """Audit read-only jumlah record dan celah metadata per tabel."""
    tabel: dict[str, dict] = {}
    for nama in _METADATA_TABEL:
        rows = _daftar_baris(session, nama)
        data = {'jumlah': len(rows)}
        if hasattr(rows[0] if rows else None, 'data_status') or nama in (
                'ingredients', 'nutrition_facts', 'nutrition_variants',
                'ingredient_allergens', 'recipes', 'recipe_ingredients',
                'prices', 'local_availability', 'seasonal_availability'):
            data['data_status_null'] = sum(
                1 for r in rows if getattr(r, 'data_status', None) is None)
        tabel[nama] = data

    nf = _daftar_baris(session, 'nutrition_facts')
    nv = _daftar_baris(session, 'nutrition_variants')
    tabel['nutrition_facts'].update({
        'value_status_null': sum(1 for r in nf if r.value_status is None),
        'value_status_terisi': sum(1 for r in nf if r.value_status is not None),
        'provenance_source_kosong': sum(1 for r in nf if not (r.source or '').strip()),
        'numeric_tanpa_value_status': sum(
            1 for r in nf if r.value_status is None and any(
                getattr(r, k) is not None for k in ns.NUTRIEN)),
        'nilai_null': sum(
            1 for r in nf for k in ns.NUTRIEN if getattr(r, k) is None),
    })
    tabel['nutrition_variants'].update({
        'value_status_null': sum(1 for r in nv if r.value_status is None),
        'numeric_tanpa_value_status': sum(
            1 for r in nv if r.value_status is None and any(
                getattr(r, k) is not None for k in ns.NUTRIEN)),
    })

    ins = _daftar_baris(session, 'ingredients')
    tabel['ingredients'].update({
        'source_data_kosong': sum(1 for r in ins if not (r.source_data or '').strip()),
        'allergens_kosong': sum(1 for r in ins if not (r.allergens or [])),
        'allergens_terisi': sum(1 for r in ins if (r.allergens or [])),
    })
    rec = _daftar_baris(session, 'recipes')
    tabel['recipes'].update({
        'source_recipe_kosong': sum(1 for r in rec if not (r.source_recipe or '').strip()),
    })
    harga = _daftar_baris(session, 'prices')
    tabel['prices'].update({
        'source_kosong': sum(1 for r in harga if not (r.source or '').strip()),
        'sumber_asumsi_awal': sum(
            1 for r in harga if (r.source or '').strip().lower() == 'asumsi_awal'),
        'region_id_null': sum(1 for r in harga if r.region_id is None),
    })
    lokal = _daftar_baris(session, 'local_availability')
    tabel['local_availability'].update({
        'source_kosong': sum(1 for r in lokal if not (r.source or '').strip()),
    })
    musim = _daftar_baris(session, 'seasonal_availability')
    tabel['seasonal_availability'].update({
        'source_kosong': sum(1 for r in musim if not (r.source or '').strip()),
    })
    alergen = _daftar_baris(session, 'ingredient_allergens')
    tabel['ingredient_allergens'].update({
        'baris_bukti': len(alergen),
        'source_kosong': sum(1 for r in alergen if not (r.source or '').strip()),
        'per_status': dict(sorted(Counter(r.status for r in alergen).items())),
    })

    kategori = {
        'data_status_null_total': sum(
            v.get('data_status_null', 0) for v in tabel.values()),
        'value_status_null_total': tabel['nutrition_facts']['value_status_null']
        + tabel['nutrition_variants']['value_status_null'],
        'numeric_tanpa_value_status_total':
            tabel['nutrition_facts']['numeric_tanpa_value_status']
            + tabel['nutrition_variants']['numeric_tanpa_value_status'],
        'provenance_kosong_total': (
            tabel['nutrition_facts']['provenance_source_kosong']
            + tabel['ingredients']['source_data_kosong']
            + tabel['recipes']['source_recipe_kosong']
            + tabel['prices']['source_kosong']
            + tabel['local_availability']['source_kosong']
            + tabel['seasonal_availability']['source_kosong']
        ),
        'alergen_legacy_tanpa_bukti': sum(
            1 for r in ins if (r.allergens or [])
            and not any(a.ingredient_id == r.id for a in alergen)),
    }
    return {'tabel': tabel, 'kategori': kategori}


def fingerprint_nilai(session: Session) -> dict[str, str]:
    """Hash kolom non-metadata untuk membuktikan tidak ada nilai yang berubah."""
    hasil = {}
    for nama, kolom in KOLOM_TIDAK_BOLEH_BERUBAH.items():
        rows = _daftar_baris(session, nama)
        data = []
        for r in rows:
            data.append({k: getattr(r, k, None) for k in kolom})
        teks = json.dumps(data, default=str, sort_keys=True)
        hasil[nama] = hashlib.sha256(teks.encode('utf-8')).hexdigest()
    return hasil


def _status_matrix(session: Session) -> dict:
    matriks = {}
    for nama in ('ingredients', 'nutrition_facts', 'nutrition_variants',
                 'ingredient_allergens', 'recipes', 'recipe_ingredients',
                 'prices', 'local_availability', 'seasonal_availability'):
        rows = _daftar_baris(session, nama)
        hitung = Counter(
            'NULL' if getattr(r, 'data_status', None) is None
            else str(getattr(r, 'data_status'))
            for r in rows
        )
        matriks[f'{nama}.data_status'] = dict(sorted(hitung.items()))
    nf = _daftar_baris(session, 'nutrition_facts')
    nilai = Counter()
    for r in nf:
        if isinstance(r.value_status, dict):
            for k in ns.NUTRIEN:
                entri = r.value_status.get(k)
                nilai[entri.get('status') if isinstance(entri, dict) else 'NULL'] += 1
        else:
            nilai['NULL'] += len(ns.NUTRIEN)
    matriks['nutrition_facts.value_status_per_nutrien'] = dict(sorted(nilai.items()))
    return matriks


def backfill_data_quality(session: Session, *, apply: bool = True) -> dict:
    """Jalankan backfill konservatif; idempotent.

    Return laporan berisi hitungan sebelum/sesudah, transisi metadata, dan
    fingerprint nilai non-metadata. Bila ``apply=False`` tidak menulis apa pun.
    """
    sebelum = audit_data(session)
    matriks_sebelum = _status_matrix(session)
    fingerprint_sebelum = fingerprint_nilai(session)
    perubahan: list[dict] = []
    ditambah: list[dict] = []
    dilewati: list[dict] = []

    def catat(tabel: str, row_id, field: str, lama, baru):
        perubahan.append({
            'tabel': tabel, 'id': row_id, 'kolom': field,
            'sebelum': lama, 'sesudah': baru,
        })

    # 1. NutritionFact + NutritionVariant: status per nutrien.
    for tabel, model in (('nutrition_facts', NutritionFact),
                         ('nutrition_variants', NutritionVariant)):
        for row in _daftar_baris(session, tabel):
            nilai = _nilai_nutrien(row)
            lama_vs = row.value_status
            bersih, galat = _susun_value_status(
                lama_vs, nilai, data_status=row.data_status,
                source=getattr(row, 'source', None),
                estimation_method=getattr(row, 'estimation_method', None))
            if galat:
                dilewati.append({'tabel': tabel, 'id': row.id,
                                 'alasan': f'value_status: {galat}'})
            elif not _sama_value_status(lama_vs, bersih):
                catat(tabel, row.id, 'value_status',
                      'NULL' if lama_vs is None else 'ada', 'terisi')
                if apply:
                    row.value_status = bersih
            # Record data_status: hanya bila NULL; berdasarkan ada/tidaknya angka.
            if getattr(row, 'data_status', None) is None:
                ada_angka = any(v is not None for v in nilai.values())
                baru = 'unverified' if ada_angka else 'unknown'
                catat(tabel, row.id, 'data_status', None, baru)
                if apply:
                    row.data_status = baru

    # 2. Ingredient: data_status konservatif.
    ada_fact = {f.ingredient_id for f in _daftar_baris(session, 'nutrition_facts')}
    for row in _daftar_baris(session, 'ingredients'):
        if row.data_status is None:
            ada_bukti = bool((row.source_data or '').strip()) or row.id in ada_fact
            baru = 'unverified' if ada_bukti else 'unknown'
            catat('ingredients', row.id, 'data_status', None, baru)
            if apply:
                row.data_status = baru

    # 3. Recipe + RecipeIngredient: draft/unverified, tanpa promosi.
    for row in _daftar_baris(session, 'recipes'):
        if row.data_status is None:
            catat('recipes', row.id, 'data_status', None, 'unverified')
            if apply:
                row.data_status = 'unverified'
    for row in _daftar_baris(session, 'recipe_ingredients'):
        if row.data_status is None:
            catat('recipe_ingredients', row.id, 'data_status', None, 'unverified')
            if apply:
                row.data_status = 'unverified'

    # 4. Price: nilai/alamat/wilayah tidak disentuh; status hanya dari sumber ada.
    for row in _daftar_baris(session, 'prices'):
        if row.data_status is None:
            baru = 'unverified' if (row.source or '').strip() else 'unknown'
            catat('prices', row.id, 'data_status', None, baru)
            if apply:
                row.data_status = baru

    # 5. Local + seasonal: status ketersediaan tetap; kualitas terpisah.
    for row in _daftar_baris(session, 'local_availability'):
        if row.data_status is None:
            baru = 'unverified' if (row.source or '').strip() else 'unknown'
            catat('local_availability', row.id, 'data_status', None, baru)
            if apply:
                row.data_status = baru
    for row in _daftar_baris(session, 'seasonal_availability'):
        if row.data_status is None:
            baru = 'unverified' if (row.source or '').strip() else 'unknown'
            catat('seasonal_availability', row.id, 'data_status', None, baru)
            if apply:
                row.data_status = baru

    # 6. IngredientAllergen: pertahankan baris ada; tambah bukti dari legacy
    #    non-kosong sebagai kandidat/unverified (tidak pernah bebas alergen).
    alergen_ada = _daftar_baris(session, 'ingredient_allergens')
    for row in alergen_ada:
        if row.data_status is None:
            baru = 'unverified' if (row.source or '').strip() else 'unknown'
            catat('ingredient_allergens', row.id, 'data_status', None, baru)
            if apply:
                row.data_status = baru
    kunci_ada = {(r.ingredient_id, r.token) for r in alergen_ada}
    for ins in _daftar_baris(session, 'ingredients'):
        for token in _token_legacy(ins.allergens):
            if (ins.id, token) in kunci_ada:
                continue
            ditambah.append({
                'tabel': 'ingredient_allergens',
                'ingredient_id': ins.id, 'token': token,
                'status': AllergenStatus.KANDIDAT.value,
                'source': 'legacy:ingredients.allergens',
                'data_status': 'unverified',
            })
            if apply:
                session.add(IngredientAllergen(
                    ingredient_id=ins.id, token=token,
                    status=AllergenStatus.KANDIDAT.value,
                    source='legacy:ingredients.allergens',
                    data_status='unverified',
                ))
            kunci_ada.add((ins.id, token))

    if apply and (perubahan or ditambah):
        session.commit()
    elif not apply:
        session.rollback()

    sesudah = audit_data(session) if apply else sebelum
    matriks_sesudah = _status_matrix(session) if apply else matriks_sebelum
    fingerprint_sesudah = (fingerprint_nilai(session) if apply
                           else fingerprint_sebelum)

    ringkasan_perubahan = Counter(
        f"{p['tabel']}.{p['kolom']}:{p['sebelum']}->{p['sesudah']}"
        for p in perubahan
    )
    return {
        'apply': apply,
        'sebelum': sebelum,
        'sesudah': sesudah,
        'matriks_sebelum': matriks_sebelum,
        'matriks_sesudah': matriks_sesudah,
        'ringkasan_perubahan': dict(sorted(ringkasan_perubahan.items())),
        'perubahan': perubahan,
        'ditambah': ditambah,
        'dilewati': dilewati,
        'fingerprint_sebelum': fingerprint_sebelum,
        'fingerprint_sesudah': fingerprint_sesudah,
        'nilai_tidak_berubah': fingerprint_sebelum == fingerprint_sesudah,
        'jumlah_perubahan': len(perubahan),
        'jumlah_ditambah': len(ditambah),
        'jumlah_dilewati': len(dilewati),
    }
