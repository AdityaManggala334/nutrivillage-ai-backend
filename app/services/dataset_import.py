"""Impor dataset NutriVillage ke basis data yang dipakai admin & mesin.

Dipakai dua jalur, satu implementasi:

* `scripts/import_nutrivillage_dataset.py` — pengisian awal / development.
* `POST /api/v1/admin/import` — unggah CSV oleh admin di dasbor.

Identitas baris memakai `code` dari CSV (B001 untuk bahan, M001 untuk menu),
sehingga mengunggah file yang sama dua kali memperbarui data, bukan menduplikasi.
Semua baris divalidasi sebelum ditulis; baris bermasalah dilaporkan per nomor
baris dan tidak menghentikan sisanya.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import (
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact, Region,
    SeasonalAvailability,
)
from app.models.enums import (
    AllergenStatus, IngredientCategory, LocalLevel, MbgSlot, PriceSourceType,
    PriceStatus, RecipeCategory, SeasonalStatus,
)
from app.models.price import Price, PriceHistory
from app.models.recipe import Recipe, RecipeIngredient
from app.models.planning import SystemConfig
from app.models.standard import AnthropometryStandard, NutritionStandard
from app.services import nutrition_status as ns

# Kolom gizi yang disimpan sebagai kolom nyata (dibaca mesin). Sisanya masuk
# NutritionFact.details supaya data TKPI tidak hilang tanpa menambah 20 kolom.
KOLOH_MESIN = {'kalori_kcal': 'calories', 'protein_g': 'protein',
               'karbohidrat_g': 'carbs', 'lemak_total_g': 'fat', 'serat_g': 'fiber',
               'gula_g': 'sugar_g', 'natrium_mg': 'sodium_mg', 'kalsium_mg': 'calcium_mg',
               'besi_mg': 'iron_mg', 'vitamin_c_mg': 'vitamin_c_mg',
               'bdd_percent': 'bdd_percent'}

# Vitamin A: prioritas hasil hitung RAE, lalu retinol asli TKPI.
GIZI_LAIN = {
    'vitamin_a_rae_mcg': 'vitamin_a_mcg',
}

KATEGORI_KE_BAHAN = {
    'serealia': IngredientCategory.POKOK, 'umbi': IngredientCategory.POKOK,
    'daging': IngredientCategory.PROTEIN, 'telur': IngredientCategory.PROTEIN,
    'ikan': IngredientCategory.PROTEIN, 'kacang': IngredientCategory.PROTEIN,
    'sayur': IngredientCategory.SAYUR, 'buah': IngredientCategory.BUAH,
    'susu': IngredientCategory.SUSU, 'bumbu': IngredientCategory.BUMBU,
    'lemak': IngredientCategory.LAINNYA, 'gula_olahan': IngredientCategory.LAINNYA,
    'minuman': IngredientCategory.LAINNYA,
}
KATEGORI_KE_SLOT = {
    'serealia': MbgSlot.POKOK, 'umbi': MbgSlot.POKOK,
    'daging': MbgSlot.HEWANI, 'telur': MbgSlot.HEWANI, 'ikan': MbgSlot.HEWANI,
    'kacang': MbgSlot.NABATI, 'sayur': MbgSlot.SAYUR, 'buah': MbgSlot.BUAH,
    'susu': MbgSlot.SUSU,
    # Kategori dataset tanpa slot MBG resmi: slot-nya dibiarkan NULL sehingga
    # biayanya tetap dihitung oleh mesin, tapi tidak dianggap slot wajib paket
    # (bumbu/lemak/gula adalah pemasok biaya & rasa, bukan komponen utama).
}
KATEGORI_MENU_KE_RESEP = {
    'olahan_nasi': RecipeCategory.MAKANAN_UTAMA, 'pokok_nasi': RecipeCategory.MAKANAN_UTAMA,
    'pokok_umbi': RecipeCategory.MAKANAN_UTAMA, 'berkuah': RecipeCategory.BERKUAH,
    'sate_panggang': RecipeCategory.LAUK, 'botok_pepes': RecipeCategory.LAUK,
    'lauk_hewani': RecipeCategory.LAUK, 'lauk_nabati': RecipeCategory.LAUK,
    'sayur_tumis': RecipeCategory.SAYUR, 'sayur_kuah': RecipeCategory.SAYUR,
    'lalapan': RecipeCategory.SAYUR, 'buah_segar': RecipeCategory.CAMILAN,
    'susu_cair': RecipeCategory.MINUMAN,
}
STATUS_HARGA_KE_LOKAL = {
    'lokal_madiun': LocalLevel.ABUNDANT, 'survei_lapangan_madiun': LocalLevel.ABUNDANT,
    'jatim': LocalLevel.AVAILABLE, 'survei_lapangan_jatim': LocalLevel.AVAILABLE,
    'retail_regional': LocalLevel.LIMITED, 'survei_lapangan': LocalLevel.AVAILABLE,
}
#: Kualitas data di balik level ketersediaan. Proxy provinsi/regional = estimasi,
#: bukan bukti ketersediaan di Kabupaten Madiun.
KUALITAS_LOKAL = {
    'lokal_madiun': 'unverified', 'survei_lapangan_madiun': 'unverified',
    'jatim': 'estimated', 'survei_lapangan_jatim': 'estimated',
    'retail_regional': 'estimated', 'survei_lapangan': 'unverified',
}
PROVINSI_BAKU = 'Jawa Timur'


class DatasetTidakValid(ValueError):
    """Berkas yang diunggah bukan dataset NutriVillage yang lengkap."""



@dataclass
class HasilImpor:
    dibuat: dict = field(default_factory=dict)
    diperbarui: dict = field(default_factory=dict)
    dihapus: dict = field(default_factory=dict)
    error: list[dict] = field(default_factory=list)

    def ringkas(self) -> dict:
        return {'dibuat': self.dibuat, 'diperbarui': self.diperbarui,
                'dihapus': self.dihapus,
                'jumlah_error': len(self.error), 'error': self.error[:50]}


def _normal(x):
    x = unicodedata.normalize('NFKD', str(x or '')).lower()
    x = re.sub(r'\([^)]*\)', ' ', x)
    x = re.sub(r'[^a-z0-9 ]', ' ', x)
    return re.sub(r'\s+', ' ', x).strip()


def _angka(x, baku=None):
    s = str(x if x is not None else '').strip().replace(',', '')
    if not s or s.lower() in ('nan', 'none', '-'):
        return baku
    try:
        return float(s)
    except ValueError:
        return baku


def _tanggal(x):
    for pola in ('%Y-%m-%d', '%m-%d-%y', '%d-%m-%Y'):
        try:
            return datetime.strptime(str(x).strip(), pola).date()
        except (ValueError, TypeError):
            continue
    return date.today()


def _baris(teks):
    return list(csv.DictReader(io.StringIO(teks.lstrip(''))))


def _pisah(teks):
    return [t.strip().lower() for t in str(teks or '').split(';') if t.strip()]


def _teks(x):
    s = str(x).strip() if x is not None else ''
    return s or None


def _sama(a, b):
    if a is None or b is None:
        return a is None and b is None
    return float(a) == float(b)


def _status_tetap(lama, berubah, dasar='unverified'):
    """Pertahankan status lama bila nilai tidak berubah dan sumber tidak diganti."""
    if not berubah and lama in ns.STATUS:
        return lama
    return dasar


def _ref_gizi(g):
    """Referensi baris sumber (asal_data + gizi_id), bukan klaim verifikasi."""
    gid = _teks(g.get('gizi_id'))
    if not gid:
        return None
    asal = _teks(g.get('asal_data'))
    ref = f'{asal}:{gid}' if asal else gid
    return ref if len(ref) >= 3 and re.search(r'[0-9_/:\-]', ref) else None


def _susun_value_status(value_lama, nilai_lama, nilai_baru, *, data_status=None,
                        source=None, ref=None, identitas_berubah=False):
    """Gabungkan status per nutrien: nilai/identitas sama -> metadata lama
    dipertahankan; nilai atau identitas berubah -> status efektif tanpa bukti."""
    value_lama = value_lama if isinstance(value_lama, dict) else {}
    usulan = {}
    for k in ns.NUTRIEN:
        entri_lama = value_lama.get(k)
        sama = (not identitas_berubah and nilai_lama is not None
                and _sama(nilai_lama.get(k), nilai_baru.get(k)))
        if sama and isinstance(entri_lama, dict):
            usulan[k] = entri_lama
        else:
            status = ns.status_efektif(k, nilai_baru, None)
            entri = {'status': status}
            if status == 'unverified' and ref:
                entri['source_ref'] = ref
            usulan[k] = entri
    return ns.validasi_value_status(usulan, nilai_baru,
                                     data_status=data_status, source=source)


#: Berkas yang dikenali mesin. 08/09/11 hanya dipakai notebook, jadi diabaikan.
BERKAS_TERKENAL = ('01_menu_komponen', '02_bahan_gizi', '03_resep_komponen',
                   '04_harga_pangan', '05_akg', '06_musim_pangan',
                   '07_alergen_bahan', '10_antropometri_zscore')

#: Batas unggah. Ditegakkan di backend (bukan hanya di layar) karena aplikasi
#: mobile memanggil FastAPI langsung tanpa melewati lapisan Next.js.
MAKS_BERKAS_MB = 10
# 01-07 + 10_antropometri (z-score anak) = 8 berkas yang dibaca mesin.
MAKS_BERKAS_JUMLAH = 8

#: Wilayah yang boleh dipakai impor. Nama lain ditolak supaya tabel `regions`
#: tidak tumbuh berisi "Lainnya", "tangerang", atau salah ketik.
WILAYAH_DIIZINKAN = ('Kabupaten Madiun', 'Kota Madiun', 'Luar Daerah')


def kenali(nama_berkas: str) -> str | None:
    kunci = (nama_berkas or '').split('/')[-1].replace(' ', '_')
    for logis in BERKAS_TERKENAL:
        if kunci.startswith(logis[:8]):
            return logis
    return None


def baca_berkas(berkas) -> dict[str, str]:
    """Terima file unggahan FastAPI -> {nama_logis: isi teks}."""
    keluaran = {}
    for item in berkas:
        logis = kenali(item.filename)
        if logis is None:
            continue
        isi = item.file.read()
        if isinstance(isi, bytes):
            isi = isi.decode('utf-8-sig', errors='replace')
        keluaran[logis] = isi
    return keluaran


async def impor_berkas(db: Session, berkas, region_nama: str = 'Kabupaten Madiun',
                       dry_run: bool = False) -> dict:
    """Versi asinkron untuk endpoint FastAPI (berkas masih di-disks async)."""
    terbaca = {}
    for item in berkas:
        logis = kenali(item.filename)
        if logis is None:
            continue
        isi = await item.read()
        terbaca[logis] = isi.decode('utf-8-sig', errors='replace') if isinstance(isi, bytes) else isi
    return impor_teks(db, terbaca, region_nama=region_nama, dry_run=dry_run)


# ------------------------------------------------------------------ writer
def _region(db: Session, nama: str) -> Region:
    r = db.scalar(select(Region).where(Region.name == nama))
    if r is None:
        r = Region(name=nama, province=PROVINSI_BAKU)
        db.add(r)
        db.flush()
    return r


def _registry_bahan(gizi_rows, resep_rows, harga_rows) -> dict:
    """Kumpulkan bahan yang benar-benar dipakai, bukan seluruh TKPI.

    1.959 baris `02_bahan_gizi.csv` adalah pustaka komposisi, bukan daftar bahan
    aplikasi. Bahan aplikasi = bahan yang muncul di resep atau punya harga.
    Kuncinya `bahan_id` (B001), dan tiap bahan menunjuk satu baris gizi.
    """
    by_id = {r.get('gizi_id', ''): r for r in gizi_rows}
    by_name = {}
    for r in gizi_rows:
        by_name.setdefault(_normal(r.get('nama_bahan')), r)

    keluaran: dict[str, dict] = {}

    def isi(kode, nama, gizi_id=None):
        if not kode:
            return
        entri = keluaran.setdefault(kode, {'nama': nama, 'gizi': None})
        if nama and not entri.get('nama'):
            entri['nama'] = nama
        if gizi_id and entri['gizi'] is None:
            entri['gizi'] = by_id.get(gizi_id)
        elif entri['gizi'] is None and nama:
            entri['gizi'] = by_name.get(_normal(nama))

    for r in harga_rows:
        isi((r.get('bahan_id') or '').strip(), (r.get('nama_bahan') or '').strip())
    for r in resep_rows:
        isi((r.get('bahan_id') or '').strip(), (r.get('nama_bahan') or '').strip(),
            (r.get('gizi_id') or '').strip())
    for kode, entri in keluaran.items():
        if entri['gizi'] is None and entri['nama']:
            entri['gizi'] = by_name.get(_normal(entri['nama']))
    return keluaran


def _siapkan_alergen(db: Session, ins: Ingredient, tokens: list[str],
                     turunkan: bool = False) -> None:
    """Sinkronkan alergen sumber tanpa menghapus baris yang bukan dari importer."""
    for token in tokens:
        token = token[:40]
        if not token:
            continue
        row = db.scalar(select(IngredientAllergen).where(
            IngredientAllergen.ingredient_id == ins.id,
            IngredientAllergen.token == token))
        if row is None:
            db.add(IngredientAllergen(
                ingredient_id=ins.id, token=token,
                status=AllergenStatus.KANDIDAT.value,
                source='07_alergen_bahan', data_status='unverified'))
        else:
            if turunkan:
                if row.status == AllergenStatus.TERVERIFIKASI.value:
                    row.status = AllergenStatus.KANDIDAT.value
                row.data_status = 'unverified'
            if not row.source:
                row.source = '07_alergen_bahan'
            if not row.data_status:
                row.data_status = 'unverified'
    for row in list(db.scalars(select(IngredientAllergen).where(
            IngredientAllergen.ingredient_id == ins.id))):
        if row.source == '07_alergen_bahan' and row.token not in tokens:
            db.delete(row)


def _siapkan_bahan(db: Session, registry, alergen_rows, hasil: HasilImpor,
                   gizi_rows=None):
    """Upsert Ingredient + NutritionFact dari registry bahan terpakai."""
    alergen_oleh_nama = {}
    for r in alergen_rows:
        alergen_oleh_nama[_normal(r.get('nama_bahan'))] = [
            a for a in _pisah(r.get('alergen')) if a]

    nomor_gizi = {}
    for i, r in enumerate(gizi_rows or [], start=2):
        gid = (r.get('gizi_id') or '').strip()
        if gid and gid not in nomor_gizi:
            nomor_gizi[gid] = i

    ada = {i.code: i for i in db.scalars(select(Ingredient)) if i.code}
    for kode, entri in sorted(registry.items()):
        nama = (entri.get('nama') or '').strip()
        if not nama:
            hasil.error.append({'berkas': '04_harga_pangan', 'baris': 0,
                                'kolom': 'nama_bahan',
                                'pesan': f'bahan {kode} tanpa nama'})
            continue
        g = entri.get('gizi') or {}
        kategori = (g.get('kategori_bahan') or '').strip()
        nama_baru = nama[:100]
        ins = ada.get(kode)
        lama_ins = ins
        if ins is None:
            ins = Ingredient(code=kode, name=nama_baru,
                             category=KATEGORI_KE_BAHAN.get(
                                 kategori, IngredientCategory.LAINNYA),
                             unit='kg')
            berubah_ins = True
            db.add(ins)
            hasil.dibuat['bahan'] = hasil.dibuat.get('bahan', 0) + 1
        else:
            berubah_ins = ins.name != nama_baru
            ins.name = nama_baru
            hasil.diperbarui['bahan'] = hasil.diperbarui.get('bahan', 0) + 1
        if kategori:
            ins.mbg_slot = KATEGORI_KE_SLOT.get(kategori)

        daftar_alergen = alergen_oleh_nama.get(_normal(nama))
        if daftar_alergen:
            ins.allergens = daftar_alergen

        sumber_data = _teks(g.get('asal_data'))
        if lama_ins is None:
            berubah_sumber = False
            ins.data_status = 'unverified'
            ins.source_data = sumber_data[:200] if sumber_data else None
        else:
            berubah_sumber = bool(
                sumber_data and (ins.source_data or '') != sumber_data[:200])
            if sumber_data:
                ins.source_data = sumber_data[:200]
            ins.data_status = _status_tetap(
                ins.data_status, berubah_ins or berubah_sumber, 'unverified')
        db.flush()
        if daftar_alergen:
            _siapkan_alergen(db, ins, daftar_alergen,
                              turunkan=berubah_ins or berubah_sumber)

        nz = db.scalar(select(NutritionFact).where(
            NutritionFact.ingredient_id == ins.id))
        baru = nz is None
        nz = nz or NutritionFact(ingredient_id=ins.id)
        detail_lama = {} if baru else dict(nz.details or {})
        nilai_lama = (None if baru else
                      {k: getattr(nz, k) for k in ns.NUTRIEN})
        for sumber, tujuan in KOLOH_MESIN.items():
            if sumber == 'bdd_percent':
                # shortcut: bdd_percent NOT NULL DEFAULT 100 memaksa sel kosong
                # jadi 100; upgrade saat skema/BDD dibuka terpisah.
                bdd = _angka(g.get(sumber))
                setattr(nz, tujuan, 100.0 if bdd is None else bdd)
            else:
                # Sel kosong berarti tidak tersedia -> NULL, bukan 0.
                setattr(nz, tujuan, _angka(g.get(sumber)))
        for sumber, tujuan in GIZI_LAIN.items():
            setattr(nz, tujuan, _angka(g.get(sumber)))
        nz.details = {k: v for k, v in g.items()
                      if k not in ('nama_bahan', 'nama_normal',
                                   'kategori_bahan', 'asal_data', 'bahan_id',
                                   'vitamin_a_rae_mcg') and str(v).strip()}
        nilai_baru = {k: getattr(nz, k) for k in ns.NUTRIEN}
        sumber_baru = _teks(g.get('asal_data'))
        sumber_lama_nz = None if baru else nz.source
        if sumber_baru:
            nz.source = sumber_baru[:100]
        elif baru:
            nz.source = 'TKPI Kemenkes RI'
        berubah_gizi = baru or any(
            not _sama(nilai_lama.get(k), nilai_baru.get(k))
            for k in ns.NUTRIEN)
        berubah_sumber_nz = bool(
            not baru and sumber_baru
            and (sumber_lama_nz or '') != sumber_baru[:100])
        gid_baru = (g.get('gizi_id') or '').strip()
        gid_lama = str(detail_lama.get('gizi_id') or '').strip()
        if not gid_lama and isinstance(nz.value_status, dict):
            for entri_nilai in nz.value_status.values():
                if not isinstance(entri_nilai, dict):
                    continue
                ref_lama = str(entri_nilai.get('source_ref') or '')
                if ':' in ref_lama:
                    gid_lama = ref_lama.rsplit(':', 1)[1]
                    break
        identitas_gizi_berubah = bool(
            not baru and (gid_lama or gid_baru) and gid_lama != gid_baru)
        try:
            nz.value_status = _susun_value_status(
                None if baru else nz.value_status, nilai_lama, nilai_baru,
                data_status=nz.data_status, source=nz.source,
                ref=_ref_gizi(g),
                identitas_berubah=identitas_gizi_berubah)
        except ns.DataTidakValid as exc:
            baris = nomor_gizi.get(gid_baru, 0)
            raise DatasetTidakValid(
                f'02_bahan_gizi baris {baris} kolom value_status '
                f'({kode}): {exc}') from exc
        nz.data_status = _status_tetap(
            None if baru else nz.data_status,
            berubah_gizi or berubah_sumber_nz or identitas_gizi_berubah,
            'unverified')
        if berubah_gizi or identitas_gizi_berubah:
            nz.estimation_method = None
        db.add(nz)
        if baru:
            hasil.dibuat['gizi'] = hasil.dibuat.get('gizi', 0) + 1
        else:
            hasil.diperbarui['gizi'] = hasil.diperbarui.get('gizi', 0) + 1
    # Hanya bahan dari CSV; bahan seed lama dibiarkan untuk _gabung_bahan_ganda.
    return {i.code: i for i in db.scalars(select(Ingredient))
            if i.code in registry}


def _gabung_bahan_ganda(db, bahan, hasil):
    """Satukan bahan lama (mis. seed manual) yang namanya sama dengan CSV.

    Tanpa ini database punya dua bahan untuk "Bawang merah": resep memakai
    yang lama tanpa harga approved, sementara harga CSV menempel di yang baru.
    Akibatnya mesin memperingatkan bahan tanpa harga padahal CSV lengkap.
    """
    kanonik = {b.id for b in bahan.values()}

    def kata(nama):
        return set(_normal(str(nama).split(',')[0]).split())

    kanonik_list = list(bahan.values())
    for lama in list(db.scalars(select(Ingredient))):
        if lama.id in kanonik:
            continue
        kunci_lama = _normal(lama.name.split(',')[0])
        calon = [b for b in kanonik_list
                 if _normal(b.name.split(',')[0]) == kunci_lama]
        if not calon:
            # Nama seed lebih pendek ("Beras", "Telur"); ambil kandidat yang
            # memuat semua kata lama, dan hanya bila pemenangnya tunggal.
            calon = [b for b in kanonik_list
                     if kata(lama.name) and kata(lama.name) <= kata(b.name)]
            if calon:
                pendek = min(len(kata(b.name)) for b in calon)
                calon = [b for b in calon if len(kata(b.name)) == pendek]
        if len(calon) != 1:
            continue
        tujuan = calon[0]
        for ri in list(db.scalars(select(RecipeIngredient).where(
                RecipeIngredient.ingredient_id == lama.id))):
            bentrok = db.scalar(select(RecipeIngredient).where(
                RecipeIngredient.recipe_id == ri.recipe_id,
                RecipeIngredient.ingredient_id == tujuan.id))
            if bentrok is not None:
                db.delete(ri)
            else:
                ri.ingredient_id = tujuan.id
        for p in db.scalars(select(Price).where(Price.ingredient_id == lama.id)):
            p.ingredient_id = tujuan.id
        for p in db.scalars(select(PriceHistory).where(
                PriceHistory.ingredient_id == lama.id)):
            p.ingredient_id = tujuan.id
        for s in list(db.scalars(select(SeasonalAvailability).where(
                SeasonalAvailability.ingredient_id == lama.id))):
            ada = db.scalar(select(SeasonalAvailability).where(
                SeasonalAvailability.ingredient_id == tujuan.id,
                SeasonalAvailability.month == s.month))
            if ada is not None:
                db.delete(s)
            else:
                s.ingredient_id = tujuan.id
        for a in list(db.scalars(select(LocalAvailability).where(
                LocalAvailability.ingredient_id == lama.id))):
            ada = db.scalar(select(LocalAvailability).where(
                LocalAvailability.ingredient_id == tujuan.id,
                LocalAvailability.region_id == a.region_id))
            if ada is not None:
                db.delete(a)
            else:
                a.ingredient_id = tujuan.id
        for al in list(db.scalars(select(IngredientAllergen).where(
                IngredientAllergen.ingredient_id == lama.id))):
            ada = db.scalar(select(IngredientAllergen).where(
                IngredientAllergen.ingredient_id == tujuan.id,
                IngredientAllergen.token == al.token))
            if ada is not None:
                db.delete(al)
            else:
                al.ingredient_id = tujuan.id
        nz = db.scalar(select(NutritionFact).where(
            NutritionFact.ingredient_id == lama.id))
        if nz is not None:
            db.delete(nz)
        db.delete(lama)
        hasil.dihapus['bahan'] = hasil.dihapus.get('bahan', 0) + 1
    db.flush()


def _hapus_menu_ganda(db, menu_rows, hasil):
    """Hapus menu seed lama yang bukan bagian dataset CSV.

    Menu buatan admin (code NULL) tidak disentuh. Seed lama memakai awalan
    `resep-`; tanpa dibuang, menu ganda ikut masuk kandidat mesin dan
    menimbulkan peringatan harga palsu.
    """
    kode = {(r.get('menu_id') or '').strip() for r in menu_rows}
    nama = {_normal((r.get('nama_menu') or '').strip()) for r in menu_rows if r.get('nama_menu')}
    for resep in list(db.scalars(select(Recipe))):
        kode_lama = resep.code or ''
        if kode_lama in kode:
            continue
        if not (kode_lama.startswith('resep-') or _normal(resep.name) in nama):
            continue
        db.delete(resep)
        hasil.dihapus['menu'] = hasil.dihapus.get('menu', 0) + 1
    db.flush()


def _siapkan_harga(db, harga_rows, bahan, region, hasil):
    existing = {}
    for p in db.scalars(
            select(Price).where(Price.region_id == region.id)
            .order_by(Price.recorded_date, Price.id)):
        existing[p.ingredient_id] = p
    for i, r in enumerate(harga_rows, start=2):
        ins = bahan.get((r.get('bahan_id') or '').strip())
        harga = _angka(r.get('harga_per_kg'))
        if ins is None:
            hasil.error.append({'berkas': '04_harga_pangan', 'baris': i,
                                'kolom': 'bahan_id',
                                'pesan': f"bahan {r.get('bahan_id')} tidak dikenal"})
            continue
        if harga is None or harga < 0:
            hasil.error.append({'berkas': '04_harga_pangan', 'baris': i,
                                'kolom': 'harga_per_kg', 'pesan': 'harga tidak valid'})
            continue
        if harga == 0:
            continue
        lama = existing.get(ins.id)
        sama = (lama is not None and float(lama.price) == harga)
        if sama:
            continue
        sumber = _teks(r.get('sumber'))
        verifikasi = (r.get('status_verifikasi') or '').strip().lower()
        kualitas = ('verified'
                    if verifikasi == 'terverifikasi' and sumber
                    else 'unverified')
        db.add(Price(ingredient_id=ins.id, region_id=region.id, price=harga,
                     unit=(r.get('satuan') or 'kg')[:20],
                     recorded_date=_tanggal(r.get('tanggal_data')),
                     source_type=PriceSourceType.MANUAL,
                     source=(sumber or 'impor dataset')[:150],
                     status=PriceStatus.APPROVED,
                     data_status=kualitas))
        key = 'harga'
        if lama:
            hasil.diperbarui[key] = hasil.diperbarui.get(key, 0) + 1
        else:
            hasil.dibuat[key] = hasil.dibuat.get(key, 0) + 1


def _siapkan_menu(db, menu_rows, gizi_rows, resep_rows, bahan, hasil):
    by_menu = {}
    for r in resep_rows:
        by_menu.setdefault(r['menu_id'], []).append(r)
    ada = {c: c for c in db.scalars(select(Recipe.code))}
    for i, r in enumerate(menu_rows, start=2):
        kode = (r.get('menu_id') or '').strip()
        nama = (r.get('nama_menu') or '').strip()
        if not kode or not nama:
            hasil.error.append({'berkas': '01_menu_komponen', 'baris': i,
                                'kolom': 'menu_id/nama_menu', 'pesan': 'kosong'})
            continue
        resep = db.scalar(select(Recipe).where(Recipe.code == kode))
        baru = resep is None
        if baru:
            resep = Recipe(code=kode)
            lama_resep = None
        else:
            lama_resep = (resep.name, resep.category, resep.meal_kind,
                          resep.servings, resep.source_recipe,
                          resep.portion_weight_g)
        resep.name = nama[:100]
        resep.category = KATEGORI_MENU_KE_RESEP.get(r.get('kategori'),
                                                    RecipeCategory.MAKANAN_UTAMA)
        resep.meal_kind = 'hidangan' if r.get('tipe') == 'hidangan' else 'komponen'
        resep.servings = 4 if resep.meal_kind == 'hidangan' else 1
        resep.description = (r.get('deskripsi') or '')[:2000] or None
        resep.is_local = bool(resep.meal_kind == 'komponen') or True
        sumber_resep = _teks(r.get('sumber_resep'))
        if sumber_resep:
            resep.source_recipe = sumber_resep[:200]
        porsi = _angka(r.get('porsi_gram'))
        if porsi is None:
            porsi = _angka(r.get('gram_edible_porsi'))
        if porsi is not None and porsi > 0:
            resep.portion_weight_g = porsi
        berubah_resep = baru or any((
            resep.name != lama_resep[0],
            resep.category != lama_resep[1],
            resep.meal_kind != lama_resep[2],
            resep.servings != lama_resep[3],
            bool(sumber_resep
                 and (lama_resep[4] or '') != sumber_resep[:200]),
            not _sama(lama_resep[5], resep.portion_weight_g),
        ))
        resep.data_status = _status_tetap(
            None if baru else resep.data_status, berubah_resep, 'unverified')
        db.add(resep)
        if baru:
            hasil.dibuat['menu'] = hasil.dibuat.get('menu', 0) + 1
        else:
            hasil.diperbarui['menu'] = hasil.diperbarui.get('menu', 0) + 1
        db.flush()

        for j, x in enumerate(by_menu.get(kode, [])):
            ins = bahan.get((x.get('bahan_id') or '').strip())
            gram = _angka(x.get('jumlah_g'))
            if ins is None or not gram or gram <= 0:
                hasil.error.append({'berkas': '03_resep_komponen',
                                    'kolom': 'bahan_id/jumlah_g',
                                    'pesan': f"{kode}: baris {j + 1} tidak lengkap"})
                continue
            satuan_asal = _teks(x.get('satuan'))
            nama_baris = (x.get('nama_bahan') or ins.name)[:100]
            lama = db.scalar(select(RecipeIngredient).where(
                RecipeIngredient.recipe_id == resep.id,
                RecipeIngredient.ingredient_id == ins.id))
            if satuan_asal:
                satuan = satuan_asal[:20]
            elif lama is not None:
                # Kolom satuan kosong saat impor ulang tidak boleh mengubah ml -> g.
                satuan = lama.unit
            else:
                satuan = 'g'
            if lama is None:
                db.add(RecipeIngredient(
                    recipe_id=resep.id, ingredient_id=ins.id, name=nama_baris,
                    quantity=gram, unit=satuan,
                    original_unit=satuan_asal[:20] if satuan_asal else None,
                    data_status='unverified'))
            else:
                berubah_ri = (
                    not _sama(lama.quantity, gram)
                    or lama.unit != satuan
                    or lama.name != nama_baris
                    or (satuan_asal and lama.original_unit != satuan_asal[:20]))
                lama.quantity = gram
                lama.unit = satuan
                lama.name = nama_baris
                if satuan_asal:
                    lama.original_unit = satuan_asal[:20]
                lama.data_status = _status_tetap(
                    lama.data_status, berubah_ri, 'unverified')



def _siapkan_musim(db, musim_rows, bahan, hasil):
    for i, r in enumerate(musim_rows, start=2):
        nama = (r.get('nama_bahan') or '').strip()
        ins = next((b for b in bahan.values() if _normal(b.name) == _normal(nama)), None)
        if ins is None:
            continue
        bulan = [int(x) for x in str(r.get('bulan_musim') or '').split(';')
                 if x.strip().isdigit()]
        sumber = _teks(r.get('sumber'))
        ada = {s.month: s for s in db.scalars(
            select(SeasonalAvailability).where(SeasonalAvailability.ingredient_id == ins.id))}
        for m in range(1, 13):
            masuk = m in bulan
            status = (SeasonalStatus.IN_SEASON if masuk
                      else SeasonalStatus.OFF_SEASON)
            # Bulan di luar daftar panen adalah turunan, bukan observasi langsung.
            kualitas = 'unverified' if masuk else 'estimated'
            if m in ada:
                row = ada[m]
                berubah = row.status != status
                if masuk:
                    teks_sumber = sumber
                elif sumber:
                    teks_sumber = f"{sumber} (komplemen bulan_musim)"[:150]
                else:
                    teks_sumber = None
                berubah_sumber = bool(
                    teks_sumber and row.source
                    and row.source != teks_sumber[:150])
                if berubah:
                    row.status = status
                if teks_sumber:
                    row.source = teks_sumber[:150]
                row.data_status = _status_tetap(
                    row.data_status, berubah or berubah_sumber, kualitas)
                continue
            if masuk:
                teks_sumber = sumber
            else:
                teks_sumber = (
                    f"{sumber or 'dataset musim'} (komplemen bulan_musim)")
            db.add(SeasonalAvailability(
                ingredient_id=ins.id, month=m, status=status,
                source=teks_sumber[:150] if teks_sumber else None,
                data_status=kualitas))
            hasil.dibuat['musim'] = hasil.dibuat.get('musim', 0) + 1


def _siapkan_lokal(db, harga_rows, bahan, region, hasil):
    for r in harga_rows:
        ins = bahan.get((r.get('bahan_id') or '').strip())
        if ins is None:
            continue
        catatan = str(r.get('catatan') or '')
        status = ''
        kualitas = 'unverified'
        for kunci, level in STATUS_HARGA_KE_LOKAL.items():
            if kunci in (str(r.get('wilayah') or '') + catatan).lower():
                status = level
                kualitas = KUALITAS_LOKAL.get(kunci, 'unverified')
                break
        if not status:
            continue
        sumber = _teks(r.get('sumber'))
        lama = db.scalar(select(LocalAvailability).where(
            LocalAvailability.ingredient_id == ins.id,
            LocalAvailability.region_id == region.id))
        if lama is None:
            db.add(LocalAvailability(
                ingredient_id=ins.id, region_id=region.id, level=status,
                source=sumber[:150] if sumber else None, data_status=kualitas))
            hasil.dibuat['lokal'] = hasil.dibuat.get('lokal', 0) + 1
        else:
            berubah = lama.level != status
            berubah_sumber = bool(
                sumber and lama.source and lama.source != sumber[:150])
            lama.level = status
            if sumber:
                lama.source = sumber[:150]
            lama.data_status = _status_tetap(
                lama.data_status, berubah or berubah_sumber, kualitas)
        ins.is_local = status != LocalLevel.LIMITED


BOBOT_BAKU = {'weight_nutrition': 0.40, 'weight_budget': 0.30,
              'weight_seasonal': 0.15, 'weight_local': 0.15}


def _siapkan_bobot(db: Session) -> None:
    """Pastikan bobot SAW ada di konfigurasi sistem agar admin dapat menyetelnya."""
    ada = {c.config_key for c in db.scalars(select(SystemConfig))}
    for kunci, nilai in BOBOT_BAKU.items():
        if kunci not in ada:
            db.add(SystemConfig(config_key=kunci, config_value=str(nilai)))


def _siapkan_akg(db, rows, hasil):
    ada = {(s.age_group, s.sex, s.physiology): s for s in db.scalars(select(NutritionStandard))}
    for i, r in enumerate(rows, start=2):
        key = ((r.get('kelompok_umur') or '').strip(),
               (r.get('jenis_kelamin') or 'Semua').strip(),
               (r.get('status_fisiologis') or 'Normal').strip())
        if not key[0]:
            hasil.error.append({'berkas': '05_akg', 'baris': i,
                                'kolom': 'kelompok_umur', 'pesan': 'kosong'})
            continue
        s = ada.get(key)
        baru = s is None
        s = s or NutritionStandard(code=(r.get('id_akg') or key[0])[:16],
                                   age_group=key[0], sex=key[1], physiology=key[2])
        s.energy_kcal = _angka(r.get('energi_kcal'), 0)
        s.protein_g = _angka(r.get('protein_g'), 0)
        s.fat_g = _angka(r.get('lemak_total_g'), 0)
        s.carb_g = _angka(r.get('karbohidrat_g'), 0)
        s.fiber_g = _angka(r.get('serat_g'), 0)
        s.calcium_mg = _angka(r.get('kalsium_mg'), 0)
        s.iron_mg = _angka(r.get('besi_mg'), 0)
        s.vitamin_a_mcg = _angka(r.get('vitamin_a_re'), 0)
        s.vitamin_c_mg = _angka(r.get('vitamin_c_mg'), 0)
        s.sodium_mg = _angka(r.get('natrium_mg'), 0)
        s.weight_kg = _angka(r.get('berat_badan_kg'))
        s.height_cm = _angka(r.get('tinggi_badan_cm'))
        db.add(s)
        k = 'akg'
        if baru:
            hasil.dibuat[k] = hasil.dibuat.get(k, 0) + 1
        else:
            hasil.diperbarui[k] = hasil.diperbarui.get(k, 0) + 1


def _siapkan_anthro(db, rows, hasil):
    ada = {(a.index_name, a.sex, float(a.age_month)): a
           for a in db.scalars(select(AnthropometryStandard))}
    for i, r in enumerate(rows, start=2):
        index = (r.get('indeks') or '').strip()
        sex = (r.get('gender') or '').strip()
        if index not in ('BB/U', 'PB/U', 'TB/U', 'BB/PB', 'BB/TB', 'IMT/U') or sex not in ('L', 'P'):
            hasil.error.append({'berkas': '10_antropometri', 'baris': i,
                                'kolom': 'indeks/gender',
                                'pesan': f'{index}/{sex} tidak dikenal'})
            continue
        if str(r.get('satuan_umur')) == 'tahun_bulan':
            bulan = int(_angka(r.get('tahun'), 0) * 12 + _angka(r.get('bulan'), 0))
        elif str(r.get('satuan_umur')) == 'bulan':
            bulan = int(_angka(r.get('x'), 0))
        else:
            continue                      # indeks berbasis cm, bukan umur
        nilai = [_angka(r.get(k), 0.0) for k in
                 ('minus3sd', 'minus2sd', 'minus1sd', 'median', 'plus1sd',
                  'plus2sd', 'plus3sd')]
        s = ada.get((index, sex, float(bulan)))
        baru = s is None
        s = s or AnthropometryStandard(index_name=index, sex=sex, age_month=bulan)
        s.minus3sd, s.minus2sd, s.minus1sd, s.median = nilai[0], nilai[1], nilai[2], nilai[3]
        s.plus1sd, s.plus2sd, s.plus3sd = nilai[4], nilai[5], nilai[6]
        db.add(s)
        if baru:
            hasil.dibuat['antropometri'] = hasil.dibuat.get('antropometri', 0) + 1


def impor_teks(db: Session, isi: dict[str, str], region_nama: str = 'Kabupaten Madiun',
               dry_run: bool = False) -> dict:
    """Terima isi CSV mentah per berkas lalu tulis ke basis data.

    ``isi`` berisi teks CSV (hasil baca berkas atau unggahan), dengan kunci nama
    logis seperti ``02_bahan_gizi``. Berkas yang tidak dikenal diabaikan.
    """
    hasil = HasilImpor()
    if '01_menu_komponen' not in isi or '02_bahan_gizi' not in isi:
        raise DatasetTidakValid(
            'Dataset wajib memuat 01_menu_komponen.csv dan 02_bahan_gizi.csv')
    for logis, teks in isi.items():
        if not str(teks).strip():
            hasil.error.append({'berkas': logis, 'baris': 0, 'kolom': '-',
                                'pesan': 'berkas kosong'})

    try:
        region = _region(db, region_nama or 'Kabupaten Madiun')
        gizi_rows = _baris(isi.get('02_bahan_gizi', ''))
        harga_rows = _baris(isi.get('04_harga_pangan', ''))
        resep_rows = _baris(isi.get('03_resep_komponen', ''))
        registry = _registry_bahan(gizi_rows, resep_rows, harga_rows)
        bahan = _siapkan_bahan(
            db, registry, _baris(isi.get('07_alergen_bahan', '')), hasil,
            gizi_rows=gizi_rows)
        _gabung_bahan_ganda(db, bahan, hasil)
        menu_rows = _baris(isi.get('01_menu_komponen', ''))
        _siapkan_menu(db, menu_rows, gizi_rows, resep_rows, bahan, hasil)
        _hapus_menu_ganda(db, menu_rows, hasil)
        _siapkan_harga(db, harga_rows, bahan, region, hasil)
        db.flush()
        baris_berharga = _isi_harga_bahan(db)
        _siapkan_musim(db, _baris(isi.get('06_musim_pangan', '')), bahan, hasil)
        _siapkan_lokal(db, harga_rows, bahan, region, hasil)
        _siapkan_bobot(db)
        _siapkan_akg(db, _baris(isi.get('05_akg', '')), hasil)
        _siapkan_anthro(db, _baris(isi.get('10_antropometri_zscore', '')), hasil)

        db.flush()
        laporan = hasil.ringkas()
        if dry_run:
            db.rollback()
            laporan['dry_run'] = True
            laporan['catatan'] = 'pratinjau: tidak ada yang ditulis'
        else:
            db.commit()
    except Exception:
        db.rollback()
        raise
    if not dry_run:
        # Gizi menu adalah turunan bahan; tanpa ini halaman menu menampilkan
        # angka lama (atau kosong) walau mesin sudah memakai angka baru.
        from app.services.engine_data import hitung_gizi_semua_menu

        laporan['gizi_menu_dihitung'] = hitung_gizi_semua_menu(db)
    laporan['jumlah_menu'] = db.query(Recipe).count()
    laporan['jumlah_bahan'] = db.query(Ingredient).count()
    laporan['bahan_berharga'] = baris_berharga
    laporan['harga'] = _laporan_harga(db)
    return laporan


def _isi_harga_bahan(db) -> int:
    """Isi `recipe_ingredients.estimated_price` dari harga pasar yang disetujui.

    Impor dataset hanya menulis takaran bahan, tanpa harga. Tanpa kolom ini,
    daftar belanja yang dihitung di browser (alur SPPG) selalu Rp 0 walau
    backend bisa menaksir lewat harga per kg. Rumusnya sama dengan
    `_aggregate`: g/ml ÷ 1000 × harga per kg/liter. Baris yang sudah berharga
    tidak disentuh.
    """
    per_kg: dict[int, float] = {}
    for p in db.scalars(
        select(Price)
        .where(Price.status == PriceStatus.APPROVED, Price.unit.in_(("kg", "liter", "l")))
        .order_by(Price.recorded_date.desc(), Price.id.desc())
    ):
        per_kg.setdefault(p.ingredient_id, float(p.price))

    diisi = 0
    for ri in db.scalars(select(RecipeIngredient)):
        if not ri.ingredient_id or float(ri.estimated_price or 0) > 0:
            continue
        if ri.unit not in ('g', 'ml'):
            continue
        harga_kg = per_kg.get(ri.ingredient_id)
        if not harga_kg:
            continue
        ri.estimated_price = float(ri.quantity) / 1000 * harga_kg
        diisi += 1
    return diisi


def _laporan_harga(db) -> dict:
    """Ringkasan harga setelah impor: approved dipakai mesin, pending antre."""
    per_status = {s.value: db.query(Price).filter(Price.status == s).count()
                  for s in PriceStatus}
    dipakai = {ri.ingredient_id for ri in db.scalars(select(RecipeIngredient))
               if ri.ingredient_id}
    disetujui = {p.ingredient_id for p in db.scalars(
        select(Price).where(Price.status == PriceStatus.APPROVED))}
    tanpa = sorted(dipakai - disetujui)
    nama = {i.id: i.name for i in db.scalars(select(Ingredient))}
    return {
        'approved': per_status.get('approved', 0),
        'pending': per_status.get('pending', 0),
        'rejected': per_status.get('rejected', 0),
        'bahan_tanpa_harga': len(tanpa),
        'contoh_bahan_tanpa_harga': [nama.get(i, str(i)) for i in tanpa[:10]],
    }
