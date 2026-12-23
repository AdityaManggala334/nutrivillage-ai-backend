"""Metadata kualitas data yang dipropagasikan tanpa mengubah angka mesin.

Semua kosakata status memakai ``app.services.nutrition_status`` (DataStatus).
Modul ini hanya menyusun salinan metadata additif: nilai numerik, status
efektif per nutrien, dan jejak sumber/konteks yang benar-benar ada di basis
data — tidak menebak sumber, densitas, atau BDD.
"""
from __future__ import annotations

import re

from app.services import nutrition_status as ns

#: Kunci nutrien snapshot/rekomendasi -> kunci kanonik ``nutrition_status``.
NUTRIEN_ENGINE = {
    'kalori': 'calories',
    'protein': 'protein',
    'lemak': 'fat',
    'karbohidrat': 'carbs',
    'serat': 'fiber',
    'gula_g': 'sugar_g',
    'natrium_mg': 'sodium_mg',
    'kalsium_mg': 'calcium_mg',
    'besi_mg': 'iron_mg',
    'vitamin_a_mcg': 'vitamin_a_mcg',
    'vitamin_c_mg': 'vitamin_c_mg',
}

#: Label kanonik untuk prompt/fallback LLM (bukan enum baru; cermin UI).
LABEL_STATUS = {
    'verified': 'Terverifikasi',
    'reviewed': 'Telah ditinjau',
    'estimated': 'Estimasi',
    'unverified': 'Belum terverifikasi',
    'unknown': 'Belum diketahui',
    'not_available': 'Tidak tersedia',
}

#: Alias kondisi bahan/resep -> kosakata tertutup ``nutrition_status.VARIANT_KEY``.
_ALIAS_KONDISI = {
    'raw': {'raw', 'mentah', 'segar'},
    'boiled': {'boiled', 'rebus', 'direbus'},
    'steamed': {'steamed', 'kukus', 'dikukus'},
    'fried': {'fried', 'goreng', 'digoreng'},
    'deep_fried': {'deep_fried', 'deep fried', 'goreng rendam'},
    'dried': {'dried', 'kering', 'dikeringkan'},
    'roasted': {'roasted', 'panggang', 'dipanggang'},
    'grilled': {'grilled', 'bakar', 'dibakar'},
    'fermented': {'fermented', 'fermentasi', 'difermentasi'},
    'processed': {'processed', 'olahan', 'diproses'},
}

#: Satuan yang dikonversi 1:1 ke gram oleh ``engine_data.KONVERSI``.
SATUAN_VOLUME = {'ml', 'liter'}

_FIELD_ENTRI = ('source_ref', 'source_url', 'reviewer', 'reviewed_at',
                'estimation_method', 'note')


def _teks(nilai) -> str | None:
    if nilai is None:
        return None
    teks = str(nilai).strip()
    return teks or None


def _entri_value_status(value_status, key: str) -> dict:
    if not isinstance(value_status, dict):
        return {}
    entri = value_status.get(key)
    return entri if isinstance(entri, dict) else {}


def _angka(nilai) -> float | None:
    if nilai is None:
        return None
    try:
        return float(nilai)
    except (TypeError, ValueError):
        return None


def meta_nutrien(
    nilai,
    value_status: dict | None,
    key: str,
    *,
    source: str | None = None,
    estimation_method: str | None = None,
    basis: str | None = None,
    condition: str | None = None,
    data_status: str | None = None,
    konversi_volume: bool = False,
) -> dict:
    """Metadata satu nutrien untuk satu baris gizi/varian.

    Status diambil dari ``status_efektif`` (override eksplisit menang; angka
    tanpa override = unverified; NULL = unknown). Status kosong selalu tanpa
    nilai/sumber/metode per nilai. ``data_status`` hanya disimpan terpisah.
    """
    angka = _angka(nilai)
    try:
        status = ns.status_efektif(key, {key: angka}, value_status, data_status)
    except Exception:  # data lama/rusak tidak boleh menjatuhkan rekomendasi
        status = 'unknown' if angka is None else 'unverified'
    if angka is None and status not in ns.STATUS_KOSONG:
        status = 'unknown'

    entri = _entri_value_status(value_status, key)
    kosong = status in ns.STATUS_KOSONG
    meta = {
        'value': None if kosong else angka,
        'status': status,
        'source': None if kosong else _teks(source),
        'source_ref': None if kosong else _teks(entri.get('source_ref')),
        'source_url': None if kosong else _teks(entri.get('source_url')),
        'reviewer': None if kosong else _teks(entri.get('reviewer')),
        'reviewed_at': None if kosong else _teks(entri.get('reviewed_at')),
        'estimation_method': (
            None if kosong
            else _teks(entri.get('estimation_method')) or _teks(estimation_method)
        ),
        'note': None if kosong else _teks(entri.get('note')),
        'basis': _teks(basis),
        'condition': _teks(condition),
        # Status record tetap terpisah dari status per nilai.
        'record_data_status': _teks(data_status),
    }
    # Konversi volume 1:1 adalah asumsi mesin, bukan bukti terverifikasi.
    if konversi_volume:
        meta['konversi_volume_1_1'] = True
        if status == 'verified':
            meta['status'] = 'unverified'
    return meta


def meta_fact(fact, *, konversi_volume: bool = False) -> dict[str, dict]:
    """Metadata per nutrien (kunci engine) dari satu ``NutritionFact``."""
    if fact is None:
        return {}
    keluaran = {}
    for engine_key, key in NUTRIEN_ENGINE.items():
        keluaran[engine_key] = meta_nutrien(
            getattr(fact, key, None) if key != 'vitamin_c_mg'
            else getattr(fact, 'vitamin_c_mg', None),
            getattr(fact, 'value_status', None),
            key,
            source=getattr(fact, 'source', None),
            estimation_method=getattr(fact, 'estimation_method', None),
            basis=getattr(fact, 'basis', None),
            condition=getattr(fact, 'condition', None),
            data_status=getattr(fact, 'data_status', None),
            konversi_volume=konversi_volume,
        )
    return keluaran


def meta_varian(varian) -> dict:
    """Metadata satu ``NutritionVariant`` tanpa mengubah angka default."""
    if varian is None:
        return {}
    nutrients = {}
    for engine_key, key in NUTRIEN_ENGINE.items():
        nutrients[engine_key] = meta_nutrien(
            getattr(varian, key, None),
            getattr(varian, 'value_status', None),
            key,
            source=getattr(varian, 'source', None) or getattr(varian, 'source_ref', None),
            estimation_method=getattr(varian, 'estimation_method', None),
            basis=getattr(varian, 'basis', None),
            condition=getattr(varian, 'condition_source', None)
            or getattr(varian, 'variant_key', None),
            data_status=getattr(varian, 'data_status', None),
        )
    return {
        'id': getattr(varian, 'id', None),
        'variant_key': getattr(varian, 'variant_key', None),
        'condition_source': getattr(varian, 'condition_source', None),
        'basis': getattr(varian, 'basis', None),
        'source': getattr(varian, 'source', None),
        'source_ref': getattr(varian, 'source_ref', None),
        'source_url': getattr(varian, 'source_url', None),
        'source_priority': getattr(varian, 'source_priority', None),
        'data_status': getattr(varian, 'data_status', None),
        'estimation_method': getattr(varian, 'estimation_method', None),
        'bdd_percent': (
            float(varian.bdd_percent) if getattr(varian, 'bdd_percent', None) is not None
            else None
        ),
        'catatan_bdd': (
            'bdd_percent varian NULL berarti tidak bersumber (jangan diisi 100).'
        ),
        'nutrien': nutrients,
    }


def _kunci_kondisi(teks: str | None) -> str | None:
    if not teks:
        return None
    bersih = re.sub(r'\s+', ' ', str(teks).strip().lower()).replace('_', ' ')
    for kunci, alias in _ALIAS_KONDISI.items():
        if bersih in {a.replace('_', ' ') for a in alias}:
            return kunci
    return None


def _norm_basis(teks: str | None) -> str:
    return re.sub(r'\s+', ' ', str(teks or '').strip().lower())


def pilih_varian_meta(daftar_varian, *, condition=None, cooking_method=None,
                      basis=None) -> dict | None:
    """Metadata varian yang kondisi/basisnya cocok eksplisit.

    Tidak pernah mencampur mentah/matang: bila kondisi tidak dikenali, tidak
    ada varian dipilih. Angka default ``nutrition_facts`` tetap dipakai mesin;
    fungsi ini hanya memilih metadata varian lewat ``pilih_varian``.
    """
    if not daftar_varian:
        return None
    kunci = _kunci_kondisi(condition) or _kunci_kondisi(cooking_method)
    if kunci is None:
        return None
    basis_diminta = _norm_basis(basis)
    kandidat = []
    for v in daftar_varian:
        if getattr(v, 'variant_key', None) != kunci:
            continue
        basis_v = _norm_basis(getattr(v, 'basis', None))
        if basis_diminta and basis_v and basis_diminta != basis_v:
            continue
        kandidat.append(v)
    if not kandidat:
        return None
    pilihan = ns.pilih_varian([
        {
            'id': getattr(v, 'id', 0),
            'variant_key': getattr(v, 'variant_key', None),
            'source_priority': getattr(v, 'source_priority', 0),
            'data_status': getattr(v, 'data_status', None),
            '_varian': v,
        }
        for v in kandidat
    ], variant_key=kunci)
    if not pilihan:
        return None
    return meta_varian(pilihan['_varian'])


def status_agregat(statuses) -> str:
    """Status gabungan konservatif dari beberapa komponen.

    - Semua komponen ``verified`` -> ``verified`` (bukti per nilai ada).
    - Campuran verified/reviewed -> ``reviewed``; tambah estimated -> ``estimated``;
      tambah unverified -> ``unverified``.
    - Ada ``unknown``/``not_available`` (nilai hilang) -> tidak pernah ``verified``:
      ``unknown`` bila ada data lain, ``not_available`` bila semuanya kosong.
    """
    daftar = [s for s in statuses if s in ns.STATUS]
    if not daftar:
        return 'not_available'
    if all(s == 'verified' for s in daftar):
        return 'verified'
    if any(s == 'unknown' for s in daftar):
        return 'unknown'
    if any(s == 'not_available' for s in daftar):
        if all(s == 'not_available' for s in daftar):
            return 'not_available'
        return 'unknown'
    if all(s in ('verified', 'reviewed') for s in daftar):
        return 'reviewed'
    if all(s in ('verified', 'reviewed', 'estimated') for s in daftar):
        return 'estimated'
    return 'unverified'


def agregasi_nutrien(meta_per_komponen: list[dict], *, nilai: float | None = None,
                     komponen: list[dict] | None = None) -> dict:
    """Gabungkan metadata per nutrien dari beberapa komponen secara konservatif.

    ``meta_per_komponen`` berisi dict meta satu nutrien per komponen. Nilai
    agregat hanya diisi bila status agregat bukan status kosong.
    """
    status = status_agregat([m.get('status') for m in meta_per_komponen if m])
    if not meta_per_komponen:
        status = 'not_available'
    kosong = status in ns.STATUS_KOSONG
    utama = meta_per_komponen[0] if meta_per_komponen else {}
    sumber_ref = [m.get('source_ref') for m in meta_per_komponen if m.get('source_ref')]
    sumber_url = [m.get('source_url') for m in meta_per_komponen if m.get('source_url')]
    metode = [m.get('estimation_method') for m in meta_per_komponen
              if m.get('estimation_method')]
    sumber = [m.get('source') for m in meta_per_komponen if m.get('source')]
    hasil = {
        'value': None if kosong else nilai,
        'status': status,
        'source': None if kosong else (sumber[0] if sumber else None),
        'source_ref': None if kosong else (sumber_ref[0] if sumber_ref else None),
        'source_url': None if kosong else (sumber_url[0] if sumber_url else None),
        'estimation_method': None if kosong else (metode[0] if metode else None),
        'basis': utama.get('basis') if not kosong else None,
        'condition': utama.get('condition') if not kosong else None,
    }
    if any(m.get('konversi_volume_1_1') for m in meta_per_komponen):
        hasil['konversi_volume_1_1'] = True
    if komponen is not None:
        hasil['komponen'] = komponen
    if kosong:
        hasil['catatan'] = (
            'Sebagian atau seluruh komponen belum memiliki data yang cukup; '
            'nilai agregat tidak ditampilkan.'
        )
    return hasil


def catatan_kualitas_teknis() -> list[str]:
    """Batasan yang wajib terlihat di metadata (tidak mengubah angka)."""
    return [
        'BDD: nutrition_facts.bdd_percent NOT NULL DEFAULT 100; angka 100 belum '
        'tentu hasil pengukuran BDD.',
        'Konversi ml/liter ke gram memakai asumsi massa jenis 1:1 (KONVERSI); '
        'hasil konversi tidak dilabeli verified dan densitas tidak dikarang.',
        'Status record (data_status) terpisah dari status per nutrien '
        '(value_status/status efektif) dan dari ketersediaan lokal/musim.',
        'Varian gizi hanya dipilih metadata-nya bila kondisi/basis cocok; angka '
        'mesin tetap memakai nutrition_facts default.',
        'Alergen: ingredients.allergens tetap daftar filter mesin; bukti '
        'ingredient_allergens ditampilkan terpisah dan daftar kosong bukan bukti '
        'bebas alergen.',
    ]
