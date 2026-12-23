"""Validasi status gizi dan identitas data produksi (Tahap 3).

Satu tempat untuk aturan yang tidak dapat ditegakkan database (isi JSON dan
kosakata), dipakai ``nutrition_facts``, ``nutrition_variants``, dan
``local_production_records``.

Tidak ada nilai yang diubah di sini: NULL tetap NULL, dan fungsi hanya
memeriksa/mengembalikan salinan yang sudah dinormalisasi.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import urlparse

from app.models.enums import DataStatus

#: Kolom gizi yang boleh muncul di `value_status`.
NUTRIEN = (
    'calories', 'protein', 'carbs', 'fat', 'fiber', 'sugar_g', 'sodium_mg',
    'calcium_mg', 'iron_mg', 'vitamin_a_mcg', 'vitamin_c_mg', 'bdd_percent',
)

#: Status sah untuk satu nilai maupun untuk satu baris.
STATUS = tuple(status.value for status in DataStatus)

#: Status yang berarti "tidak ada nilai", sehingga tidak boleh menemani angka
#: dan tidak pernah dipakai sebagai sumber angka gizi.
STATUS_KOSONG = (DataStatus.UNKNOWN.value, DataStatus.NOT_AVAILABLE.value)

#: Field metadata yang sah untuk setiap status nilai.
_FIELD_STATUS = {
    DataStatus.VERIFIED.value: frozenset({'source_ref', 'source_url'}),
    DataStatus.REVIEWED.value: frozenset({
        'source_ref', 'source_url', 'reviewer', 'reviewed_at'}),
    DataStatus.ESTIMATED.value: frozenset({
        'source_ref', 'source_url', 'estimation_method'}),
    DataStatus.UNVERIFIED.value: frozenset({'source_ref', 'source_url'}),
    DataStatus.UNKNOWN.value: frozenset(),
    DataStatus.NOT_AVAILABLE.value: frozenset(),
}

#: Tipe angka yang diterima dari JSON/database.
_ANGKA = (int, float, Decimal)

#: Peringkat untuk pemilihan varian. `reviewed` lebih rendah dari `verified`.
RANK_STATUS = {
    'verified': 5,
    'reviewed': 4,
    'estimated': 3,
    'unverified': 2,
    'unknown': 0,
    'not_available': 0,
}

#: Kosakata tertutup untuk kondisi pengolahan.
VARIANT_KEY = ('raw', 'boiled', 'steamed', 'fried', 'deep_fried', 'dried',
               'roasted', 'grilled', 'fermented', 'processed')

#: Hanya dua jenis; musim dan ketersediaan aktual punya tabel sendiri.
DATA_KIND = ('annual_production', 'periodic_production')

#: Penanda "tidak ada". Berisi NUL sehingga tidak mungkin dihasilkan dari
#: input biasa setelah normalisasi (karakter kontrol dibuang).
_NULL = '\x00null'


class DataTidakValid(ValueError):
    """Nilai melanggar aturan; importer wajib menolak baris, bukan menebak."""


# --------------------------------------------------------------------- utilitas
def _bersih(teks) -> str:
    """Trim, rapatkan spasi, buang karakter kontrol. None/kosong -> penanda NULL."""
    if teks is None:
        return _NULL
    s = re.sub(r'[\x00-\x1f\x7f]', ' ', str(teks))
    s = re.sub(r'\s+', ' ', s).strip()
    return s or _NULL


def _kunci(teks) -> str:
    """Normalisasi untuk nilai identitas yang tidak case-sensitive."""
    return _bersih(teks).casefold()


def _ada(teks) -> bool:
    return _bersih(teks) != _NULL


def _serial(bagian: list) -> str:
    """Serialisasi tanpa pemisah mentah: JSON array pasangan [label, nilai].

    Menggabung string dengan '|' membuat ('a|b','c') dan ('a','b|c') bertabrakan;
    bentuk JSON tidak memiliki masalah itu.
    """
    return json.dumps([[k, v] for k, v in bagian], ensure_ascii=False,
                      separators=(',', ':'), sort_keys=False)


def _hash(teks: str) -> str:
    return hashlib.sha256(teks.encode('utf-8')).hexdigest()[:32]


def kunci_variant(ingredient_id: int, variant_key: str, source_ref: str | None,
                  basis: str | None) -> str:
    """Identitas satu catatan varian: bahan + kondisi + sumber + basis.

    Sumber berbeda (TKPI vs USDA) untuk bahan dan kondisi yang sama adalah dua
    catatan berbeda, bukan duplikat. NULL dan string kosong dianggap sama-sama
    "tidak ada" dan memakai penanda khusus yang tidak bisa bertabrakan.
    """
    return _hash(_serial([
        ('ingredient_id', str(int(ingredient_id))),
        ('variant_key', _kunci(variant_key)),
        ('source_ref', _kunci(source_ref)),
        ('basis', _kunci(basis)),
    ]))


def kunci_dedupe_produksi(*, commodity_name: str, region_id: int | None,
                          region_name: str | None, period_year: int,
                          period_month: int | None, data_kind: str,
                          unit: str | None, source_institution: str | None,
                          source_url: str | None,
                          source_document_id: str | None) -> str:
    """Identitas observasi. ``value`` sengaja tidak ikut: koreksi nilai
    memperbarui baris yang sama dan tercatat di tabel riwayat."""
    if region_id:
        wilayah_jenis, wilayah_nilai = 'id', str(int(region_id))
    elif _ada(region_name):
        wilayah_jenis, wilayah_nilai = 'name', _kunci(region_name)
    else:
        wilayah_jenis, wilayah_nilai = 'none', _NULL
    return _hash(_serial([
        ('commodity', _kunci(commodity_name)),
        ('region_kind', wilayah_jenis),
        ('region_value', wilayah_nilai),
        ('year', str(int(period_year))),
        ('month', _NULL if period_month is None else str(int(period_month))),
        ('kind', _kunci(data_kind)),
        ('unit', _kunci(unit)),
        ('institution', _kunci(source_institution)),
        ('url', _kunci(source_url)),
        ('document', _kunci(source_document_id)),
    ]))


# ------------------------------------------------------------------ status gizi
def _muat_value_status(payload) -> dict:
    """Parse payload JSON/dict; kosong dan ``null`` menjadi objek kosong."""
    if payload is None:
        return {}
    if isinstance(payload, (bytes, bytearray)):
        try:
            payload = bytes(payload).decode('utf-8')
        except UnicodeDecodeError as exc:
            raise DataTidakValid(
                'value_status: JSON tidak valid (UTF-8)') from exc
    if isinstance(payload, str):
        if not payload.strip():
            return {}
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError) as exc:
            raise DataTidakValid(
                f'value_status: JSON tidak valid: {exc}') from exc
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise DataTidakValid('value_status harus objek JSON')
    return payload


def _teks(entri: dict, kunci: str, konteks: str) -> str | None:
    nilai = entri.get(kunci)
    if nilai is None:
        return None
    if not isinstance(nilai, str):
        raise DataTidakValid(f'{konteks}.{kunci}: harus teks')
    nilai = nilai.strip()
    return nilai or None


def _ref_terlacak(ref: str) -> bool:
    """Referensi harus spesifik, bukan sekadar nama lembaga umum."""
    return len(ref) >= 3 and re.search(r'[0-9_/:\-]', ref) is not None


def _url_terlacak(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ('http', 'https') and bool(parsed.netloc)


def _tanggal_terlacak(teks: str, konteks: str) -> None:
    for parser in (date.fromisoformat, datetime.fromisoformat):
        try:
            parser(teks)
            return
        except ValueError:
            continue
    raise DataTidakValid(f'{konteks}.reviewed_at: tanggal ISO tidak valid')


def _cek_sumber(status, sumber, metode, konteks):
    if status == 'verified' and not _ada(sumber):
        raise DataTidakValid(f'{konteks}: status verified wajib punya sumber')
    if status == 'estimated' and not _ada(metode):
        raise DataTidakValid(
            f'{konteks}: status estimated wajib punya metode estimasi')
    if status in STATUS_KOSONG and (_ada(sumber) or _ada(metode)):
        raise DataTidakValid(
            f'{konteks}: status {status} tidak boleh menyertakan sumber/metode')


def _cek_baris(status, sumber, metode, konteks):
    """Aturan tingkat baris: hanya syarat positif yang ditegakkan.

    Larangan "status kosong tidak boleh punya sumber" berlaku per nilai, bukan
    per baris — kolom `source` sebuah baris tetap berguna sebagai asal dataset.
    """
    if status not in STATUS:
        raise DataTidakValid(f'{konteks}: status tidak sah {status!r}')
    if status == 'verified' and not _ada(sumber):
        raise DataTidakValid(f'{konteks}: status verified wajib punya sumber')
    if status == 'estimated' and not _ada(metode):
        raise DataTidakValid(
            f'{konteks}: status estimated wajib punya metode estimasi')


def validasi_value_status(payload, nilai: dict, *, data_status: str | None = None,
                          source: str | None = None,
                          estimation_method: str | None = None) -> dict:
    """Periksa dan normalisasi ``value_status`` per nutrien.

    ``data_status``, ``source``, dan ``estimation_method`` dipertahankan agar
    pemanggil lama tidak pecah. Status record tidak dipakai sebagai fallback
    status nutrien; bukti harus ada pada entri nilai itu sendiri.
    """
    if not isinstance(nilai, dict):
        raise DataTidakValid('nilai harus objek {nama_nutrien: angka/NULL}')
    payload = _muat_value_status(payload)

    bersih: dict[str, dict] = {}
    for kunci, entri in payload.items():
        if kunci not in NUTRIEN:
            raise DataTidakValid(f'value_status: nutrien tidak dikenal {kunci!r}')
        if not isinstance(entri, dict):
            raise DataTidakValid(f'value_status.{kunci}: entri harus objek')

        status = str(entri.get('status') or '').strip().lower()
        if status not in STATUS:
            raise DataTidakValid(
                f'value_status.{kunci}: status tidak sah {status!r}')

        konteks = f'value_status.{kunci}'
        field_izin = _FIELD_STATUS[status]
        field_asing = set(entri) - {'status', 'note'} - field_izin
        if field_asing:
            raise DataTidakValid(
                f'{konteks}: field tidak sah untuk status {status}: '
                f'{sorted(field_asing)}')

        angka = nilai.get(kunci)
        if angka is not None and (
                isinstance(angka, bool) or not isinstance(angka, _ANGKA)):
            raise DataTidakValid(f'{konteks}: nilai harus angka atau NULL')
        if status in STATUS_KOSONG:
            if angka is not None:
                raise DataTidakValid(
                    f'{konteks}: status {status} tetapi nilainya terisi')
        elif angka is None:
            raise DataTidakValid(
                f'{konteks}: nilai NULL tidak boleh berstatus {status}')

        sumber_ref = _teks(entri, 'source_ref', konteks)
        sumber_url = _teks(entri, 'source_url', konteks)
        reviewer = _teks(entri, 'reviewer', konteks)
        reviewed_at = _teks(entri, 'reviewed_at', konteks)
        metode = _teks(entri, 'estimation_method', konteks)
        catatan = _teks(entri, 'note', konteks)

        if sumber_ref is not None and not _ref_terlacak(sumber_ref):
            raise DataTidakValid(
                f'{konteks}.source_ref: referensi tidak spesifik')
        if sumber_url is not None and not _url_terlacak(sumber_url):
            raise DataTidakValid(f'{konteks}.source_url: URL tidak valid')
        if reviewed_at is not None:
            _tanggal_terlacak(reviewed_at, konteks)

        if status == DataStatus.VERIFIED.value and not (sumber_ref or sumber_url):
            raise DataTidakValid(
                f'{konteks}: status verified wajib punya source_ref atau source_url')
        if status == DataStatus.REVIEWED.value:
            if not reviewer:
                raise DataTidakValid(
                    f'{konteks}: status reviewed wajib punya reviewer')
            if not reviewed_at:
                raise DataTidakValid(
                    f'{konteks}: status reviewed wajib punya reviewed_at')
        if status == DataStatus.ESTIMATED.value and not metode:
            raise DataTidakValid(
                f'{konteks}: status estimated wajib punya estimation_method')

        nilai_bersih = {'status': status}
        for nama, isi in (
            ('source_ref', sumber_ref),
            ('source_url', sumber_url),
            ('reviewer', reviewer),
            ('reviewed_at', reviewed_at),
            ('estimation_method', metode),
            ('note', catatan),
        ):
            if isi is not None:
                nilai_bersih[nama] = isi
        bersih[kunci] = nilai_bersih

    return bersih


def status_efektif(kunci: str, nilai: dict, value_status: dict | None,
                   data_status: str | None = None) -> str:
    """Status efektif satu nutrien; ``data_status`` tidak menjadi fallback.

    NULL tanpa override -> ``unknown``. Angka tanpa override -> ``unverified``.
    Override eksplisit harus sudah lolos ``validasi_value_status``.
    """
    if not isinstance(nilai, dict):
        raise DataTidakValid('nilai harus objek {nama_nutrien: angka/NULL}')
    entri = _muat_value_status(value_status).get(kunci)
    if entri:
        if not isinstance(entri, dict):
            raise DataTidakValid(f'value_status.{kunci}: entri harus objek')
        status = str(entri.get('status') or '').strip().lower()
        if status not in STATUS:
            raise DataTidakValid(
                f'value_status.{kunci}: status tidak sah {status!r}')
        return status
    if nilai.get(kunci) is None:
        return DataStatus.UNKNOWN.value
    return DataStatus.UNVERIFIED.value


# ---------------------------------------------------------------------- varian
def validasi_variant(*, variant_key, sumber, data_status, estimation_method,
                     nilai: dict) -> str:
    if variant_key not in VARIANT_KEY:
        raise DataTidakValid(f'variant_key tidak dikenal: {variant_key!r}')
    if not _ada(sumber) and not _ada(estimation_method):
        raise DataTidakValid('varian wajib punya sumber atau metode estimasi')
    _cek_baris(data_status, sumber, estimation_method, 'varian')
    if not any(v is not None for v in nilai.values()):
        raise DataTidakValid('varian tidak boleh kosong tanpa satu pun nilai')
    return variant_key


def pilih_varian(kandidat: list[dict], *, variant_key: str | None = None):
    """Pilih satu catatan varian untuk angka gizi.

    **Belum dipakai engine.** Ini dokumentasi aturan + fungsi murni teruji.

    Urutan:
    1. ``nutrition_facts`` (default) dipakai lebih dulu bila tersedia/valid —
       pemanggil yang memutuskan, bukan fungsi ini.
    2. varian dengan ``variant_key`` yang diminta bila ada.
    3. ``source_priority`` terbesar.
    4. peringkat ``data_status``: verified > reviewed > estimated > unverified.
    5. ``id`` terkecil sebagai pemecah seri terakhir.

    ``unknown`` dan ``not_available`` tidak pernah menjadi sumber angka.

    ``reviewed`` berarti sudah ditinjau manusia/ahli tetapi **belum** diverifikasi
    ke sumber primer; ia tidak boleh diperlakukan sebagai ``verified``.
    """
    layak = [v for v in kandidat if v.get('data_status') not in STATUS_KOSONG]
    if variant_key:
        cocok = [v for v in layak if v.get('variant_key') == variant_key]
        if cocok:
            layak = cocok
    layak.sort(key=lambda v: (
        -int(v.get('source_priority') or 0),
        -RANK_STATUS.get(v.get('data_status'), 0),
        int(v.get('id') or 0),
    ))
    return layak[0] if layak else None


# -------------------------------------------------------------------- produksi
def validasi_produksi(*, commodity_name, region_id, region_name, period_year,
                      period_month, data_kind, value, unit, mapping_status,
                      ingredient_id, data_status: str = 'unverified',
                      estimation_method: str | None = None,
                      source_institution: str | None = None,
                      source_url: str | None = None) -> None:
    if not _ada(commodity_name):
        raise DataTidakValid('commodity_name wajib diisi')
    if not region_id and not _ada(region_name):
        raise DataTidakValid(
            'wilayah wajib: isi region_id atau region_name '
            "(gunakan 'tidak_diketahui' bila memang tidak jelas)")
    if data_kind not in DATA_KIND:
        raise DataTidakValid(f'data_kind tidak dikenal: {data_kind!r}')
    if data_kind == 'annual_production' and period_month is not None:
        raise DataTidakValid('annual_production tidak boleh punya period_month')
    if data_kind == 'periodic_production':
        if period_month is None:
            raise DataTidakValid('periodic_production wajib punya period_month')
        if not 1 <= int(period_month) <= 12:
            raise DataTidakValid('period_month harus 1-12')
    if not period_year:
        raise DataTidakValid('period_year wajib diisi')
    if value is not None:
        if float(value) < 0:
            raise DataTidakValid('value tidak boleh negatif')
        if not _ada(unit):
            raise DataTidakValid('unit wajib diisi bila value ada')
    if ingredient_id is None and mapping_status != 'unmapped':
        raise DataTidakValid(
            'ingredient_id kosong hanya sah dengan mapping_status=unmapped')
    if ingredient_id is not None and mapping_status == 'unmapped':
        raise DataTidakValid(
            'mapping_status=unmapped tetapi ingredient_id terisi')

    # Aturan status yang sama dengan gizi, dinilai dari gabungan sumber.
    if data_status not in STATUS:
        raise DataTidakValid(f'produksi: status tidak sah {data_status!r}')
    sumber = ' | '.join(x for x in (source_institution, source_url) if _ada(x))
    _cek_sumber(data_status, sumber, estimation_method, 'produksi')
