"""Bangun snapshot data mesin rekomendasi dari basis data.

Inilah satu-satunya tempat mesin rekomendasi membaca tabel. Semua angka yang
dirawat admin — gizi bahan, BDD, alergen, slot MBG, harga, musim, ketersediaan
lokal, acuan AKG, titik z-score, dan bobot SAW — masuk ke perhitungan lewat modul
ini. Admin mengubah data, rekomendasi berikutnya ikut berubah; tidak ada salinan
angka di tempat lain.

Snapshot berbentuk kamus biasa agar `app.services.nutrition_core` tetap dapat
diuji tanpa koneksi basis data.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.models.catalog import (
    Ingredient, IngredientAllergen, LocalAvailability, NutritionFact,
    NutritionVariant, Region, SeasonalAvailability,
)
from app.models.enums import LocalLevel, PriceStatus, SeasonalStatus
from app.models.planning import SystemConfig
from app.models.price import Price
from app.models.recipe import Recipe, RecipeIngredient
from app.models.standard import AnthropometryStandard, NutritionStandard
from app.services import data_quality as dq
from app.services import nutrition_core as core

SKOR_LOKAL = {LocalLevel.ABUNDANT: 1.0, LocalLevel.AVAILABLE: 0.6, LocalLevel.LIMITED: 0.2}
SKOR_LOKAL_BAKU = 0.5
SKOR_MUSIM_BAKU = 0.5

# Satuan -> gram/ml. Bahan cair memakai liter, selain itu kilogram.
#
# Daftar ini dulu tidak memuat satuan pasar yang umum ("1 ikat kangkung",
# "2 buah jagung"). Karena nilai bawaan `_gram` adalah 1.000 g, satu ikat
# kangkung dihitung 1 kg dan satu menu melonjak jadi ribuan kkal per porsi.
# Sekarang satuan pasar didefinisikan, dan satuan tak dikenal dilaporkan lewat
# `satuan_tidak_dikenal` alih-alih diam-diam dianggap 1 kg.
KONVERSI = {
    'kg': 1000.0, 'liter': 1000.0, 'g': 1.0, 'gram': 1.0, 'ml': 1.0,
    'pcs': 100.0, 'butir': 55.0, 'sachet': 20.0, 'siung': 5.0,
    'ikat': 250.0, 'buah': 150.0, 'lembar': 5.0, 'ekor': 150.0,
    'potong': 80.0, 'biji': 10.0, 'ruas': 10.0, 'gelas': 200.0,
    'cangkir': 240.0, 'sdm': 15.0, 'sdt': 5.0, 'sendok': 15.0,
}

class SatuanTidakDikenal(ValueError):
    """Satuan resep tidak ada di ``KONVERSI``.

    Bobot tidak ditebak. Sebelumnya satuan tak dikenal dihitung 1.000 g per
    unit, sehingga "1 ikat kangkung" menjadi 1 kg. Pemanggil wajib menangani
    galat ini dengan melaporkannya, bukan menggantinya dengan angka.
    """

    def __init__(self, satuan: str):
        self.satuan = satuan
        super().__init__(f"satuan resep tidak dikenal: {satuan!r}")


# Satuan tak dikenal yang ditemui pada perhitungan terakhir (untuk peringatan).
_satuan_asumsi: set[str] = set()


def _gram(jumlah, satuan):
    """Gram dari (jumlah, satuan). Melempar ``SatuanTidakDikenal`` bila asing."""
    nama = str(satuan or '').strip().lower()
    faktor = KONVERSI.get(nama)
    if faktor is None:
        _satuan_asumsi.add(nama or '(kosong)')
        raise SatuanTidakDikenal(nama or '(kosong)')
    return float(jumlah or 0) * faktor


def satuan_asumsi_terpakai() -> list[str]:
    """Satuan yang tidak ada di KONVERSI dan harus diperbaiki admin."""
    return sorted(_satuan_asumsi)


def reset_satuan_asumsi() -> None:
    _satuan_asumsi.clear()

KUNCI_BOBOT = {'N': 'weight_nutrition', 'A': 'weight_budget',
               'M': 'weight_seasonal', 'L': 'weight_local'}

#: Zat gizi yang dibaca mesin. NULL pada salah satu kunci berarti "tidak
#: tersedia", bukan nol; menu ditandai supaya tidak dinilai seolah-olah 0 kcal.
GIZI_KUNCI = ('kalori', 'protein', 'lemak', 'karbohidrat', 'serat', 'gula_g',
              'natrium_mg', 'kalsium_mg', 'besi_mg', 'vitamin_a_mcg',
              'vitamin_c_mg')


def _punya_tabel(db: Session, nama: str) -> bool:
    """Apakah tabel ada; fixture uji lama kadang membuat subset tabel saja."""
    try:
        return inspect(db.connection()).has_table(nama)
    except Exception:  # noqa: BLE001
        return False


def _peta_harga(db: Session) -> dict[int, float]:
    """Harga approved terbaru per bahan, tanpa membedakan wilayah.

    Data harga yang tersedia dipakai untuk semua pengguna supaya besaran biaya
    tetap bermakna. Wilayah pengguna tidak mengubah harga satuan.
    """
    baris = db.scalars(
        select(Price)
        .where(Price.status.in_([PriceStatus.APPROVED]))
        .order_by(Price.recorded_date.desc(), Price.id.desc())
    ).all()
    harga: dict[int, float] = {}
    for p in baris:
        harga.setdefault(p.ingredient_id, float(p.price))
    return harga


def _peta_musim(db: Session) -> dict[int, float]:
    """Fraksi bulan panen (0-1). Bahan tanpa baris dianggap netral."""
    hitung = defaultdict(lambda: [0.0, 0])
    for s in db.scalars(select(SeasonalAvailability)).unique():
        row = hitung[s.ingredient_id]
        if s.status == SeasonalStatus.IN_SEASON:
            row[0] += 1.0
        elif s.status == SeasonalStatus.SHOULDER:
            row[0] += 0.5
        row[1] += 1
    return {iid: (v[0] / 12.0) for iid, v in hitung.items()}


def _peta_lokal(db: Session) -> dict[int, float]:
    """Skor ketersediaan lokal per bahan, sama untuk semua wilayah."""
    keluaran: dict[int, float] = {}
    for row in db.scalars(
        select(LocalAvailability).order_by(LocalAvailability.id)
    ).unique():
        keluaran.setdefault(row.ingredient_id, SKOR_LOKAL.get(row.level, SKOR_LOKAL_BAKU))
    return keluaran


def _peta_musim_meta(db: Session) -> dict[int, dict]:
    """Metadata sumber/status baris musim per bahan; skor musim tidak berubah."""
    meta: dict[int, dict] = {}
    for row in db.scalars(select(SeasonalAvailability).order_by(SeasonalAvailability.id)):
        entri = meta.setdefault(row.ingredient_id, {
            'status_ketersediaan': set(), 'sumber': set(),
            'data_status': set(), 'bulan': 0,
        })
        entri['bulan'] += 1
        entri['status_ketersediaan'].add(
            row.status.value if hasattr(row.status, 'value') else str(row.status or ''))
        if row.source:
            entri['sumber'].add(row.source)
        if row.data_status:
            entri['data_status'].add(row.data_status)
    hasil = {}
    for iid, entri in meta.items():
        data_status = sorted(entri['data_status'])
        hasil[iid] = {
            'bulan_tercatat': entri['bulan'],
            'status_ketersediaan': sorted(entri['status_ketersediaan']),
            'sumber': sorted(entri['sumber']),
            'data_status': dq.status_agregat(
                data_status) if data_status else 'unknown',
            'terpisah_dari_kualitas_gizi': True,
            'catatan': (
                'Status musim (in_season/shoulder/off_season/unknown) terpisah '
                'dari status kualitas data gizi.'
            ),
        }
    return hasil


def _peta_lokal_meta(db: Session) -> dict[int, dict]:
    """Metadata ketersediaan lokal per bahan (level terpisah dari data_status)."""
    meta: dict[int, dict] = {}
    for row in db.scalars(
        select(LocalAvailability).order_by(LocalAvailability.id)
    ).unique():
        meta.setdefault(row.ingredient_id, {
            'level': row.level.value if hasattr(row.level, 'value') else str(row.level or ''),
            'sumber': row.source,
            'data_status': row.data_status,
            'region_id': row.region_id,
            'terpisah_dari_kualitas_gizi': True,
        })
    return meta


def _akg(db: Session) -> dict:
    """{(kelompok, kelamin): nilai}, plus kunci tanpa kelamin sebagai cadangan."""
    keluaran: dict = {}
    for s in db.scalars(select(NutritionStandard).order_by(NutritionStandard.id)):
        nilai = {
            'kelompok_umur': s.age_group, 'jenis_kelamin': s.sex,
            'energi_kcal': s.energy_kcal, 'protein_g': s.protein_g,
            'lemak_total_g': s.fat_g, 'karbohidrat_g': s.carb_g,
            'serat_g': s.fiber_g, 'kalsium_mg': s.calcium_mg,
            'besi_mg': s.iron_mg, 'vitamin_a_mcg': s.vitamin_a_mcg,
            'vitamin_c_mg': s.vitamin_c_mg, 'natrium_mg': s.sodium_mg,
            'berat_badan_kg': s.weight_kg, 'tinggi_badan_cm': s.height_cm,
        }
        keluaran[(s.age_group, s.sex)] = nilai
        keluaran.setdefault(s.age_group, nilai)
    return keluaran


def _antro(db: Session) -> dict:
    tabel = defaultdict(list)
    query = select(AnthropometryStandard).order_by(
        AnthropometryStandard.index_name, AnthropometryStandard.sex,
        AnthropometryStandard.age_month)
    for r in db.scalars(query):
        # PB/U (berbaring, 0-23 bln) dan TB/U (berdiri, 25-60 bln) adalah satu
        # kurva pertumbuhan; digabung supaya balita punya acuan yang benar.
        indeks = 'TB/U' if r.index_name == 'PB/U' else r.index_name
        tabel[(indeks, r.sex)].append((
            float(r.age_month),
            [(-3, float(r.minus3sd)), (-2, float(r.minus2sd)), (-1, float(r.minus1sd)),
             (0, float(r.median)), (1, float(r.plus1sd)), (2, float(r.plus2sd)),
             (3, float(r.plus3sd))]))
    return {k: v for k, v in tabel.items() if len(v) >= 2}


def _bobot(db: Session) -> dict:
    nilai = {k: v for k, v in db.execute(
        select(SystemConfig.config_key, SystemConfig.config_value))}
    bobot = {k: float(nilai[f]) if nilai.get(f) is not None else core.BOBOT_SAW_BAKU[k]
             for k, f in KUNCI_BOBOT.items()}
    if abs(sum(bobot.values()) - 1.0) > 1e-6:
        total = sum(bobot.values()) or 1.0
        bobot = {k: v / total for k, v in bobot.items()}
    return bobot


def _porsi(nilai) -> int:
    """Resep dengan 1 porsi tidak perlu dibagi; selain itu bagi per porsi."""
    return max(int(nilai or 1), 1)


def bangun_snapshot(db: Session, region_nama: str | None = None) -> dict:
    """Kembalikan snapshot siap pakai untuk `nutrition_core`.

    Bahan tanpa harga tidak digagalkan — dicatat di `bahan_tanpa_harga` supaya
    API bisa memperingatkan bahwa biaya menunya terlalu rendah. Satuan bahan
    yang tidak ada di tabel konversi dihitung dengan asumsi 100 g dan dilaporkan
    di `satuan_tidak_dikenal`, bukan diam-diam dianggap 1 kg.
    """
    reset_satuan_asumsi()
    region_id = None
    if region_nama:
        region_id = db.scalar(select(Region.id).where(Region.name == region_nama))
        if region_id is None:
            region_id = db.scalar(select(Region.id).where(
                Region.name.ilike(f'%{region_nama}%')))

    semua_bahan = list(db.scalars(select(Ingredient)))
    final_bahan = [i for i in semua_bahan if getattr(i, 'dataset_version', None) == 'FINAL_5B311' and getattr(i, 'is_active', False)]
    bahan = {i.id: i for i in (final_bahan or semua_bahan)}
    gizi = {n.ingredient_id: n for n in db.scalars(select(NutritionFact)) if n.ingredient_id in bahan}
    harga = _peta_harga(db)
    musim = _peta_musim(db)
    lokal = _peta_lokal(db)
    musim_meta = _peta_musim_meta(db)
    lokal_meta = _peta_lokal_meta(db)
    varian: dict[int, list] = defaultdict(list)
    if _punya_tabel(db, 'nutrition_variants'):
        for v in db.scalars(select(NutritionVariant).order_by(NutritionVariant.id)):
            varian[v.ingredient_id].append(v)
    alergen_db: dict[int, list] = defaultdict(list)
    if _punya_tabel(db, 'ingredient_allergens'):
        for a in db.scalars(select(IngredientAllergen).order_by(IngredientAllergen.id)):
            alergen_db[a.ingredient_id].append(a)

    semua_resep = list(db.scalars(select(Recipe).order_by(Recipe.id)))
    final_resep = [r for r in semua_resep if getattr(r, 'dataset_version', None) == 'FINAL_5B311' and getattr(r, 'is_active', False) and getattr(r, 'eligibility_resep', None) != 'QUARANTINED']
    dipilih_resep = final_resep or semua_resep
    res_ids = {r.id for r in dipilih_resep}
    komposisi = defaultdict(list)
    for ri in db.scalars(select(RecipeIngredient).order_by(RecipeIngredient.id)):
        if ri.recipe_id in res_ids:
            komposisi[ri.recipe_id].append(ri)

    menu: dict = {}
    menu_tidak_valid: list[dict] = []
    tanpa_harga: set[str] = set()
    for r in dipilih_resep:
        porsi = _porsi(r.servings)
        akum = defaultdict(float)
        hilang: set[str] = set()
        bagian = []
        gram_slot = 0.0
        w_lokal = w_musim = 0.0
        alergen, alergen_pasti = set(), True
        alergen_belum_diketahui = False
        daftar_bahan, slot = [], set()
        satuan_rusak = None
        meta_nutrien_komponen: dict[str, list[dict]] = defaultdict(list)
        komponen_per_nutrien: dict[str, list[dict]] = defaultdict(list)
        bukti_alergen: list[dict] = []
        bahan_alergen_tanpa_bukti = 0
        bukti_ada_status_unknown = False
        bukti_ada_status_kandidat = False
        sumber_lokal: set[str] = set()
        sumber_musim: set[str] = set()
        status_lokal: set[str] = set()
        status_musim: set[str] = set()
        for ri in komposisi.get(r.id, []):
            ins = bahan.get(ri.ingredient_id) if ri.ingredient_id else None
            try:
                gram = _gram(ri.quantity, ri.unit)
            except SatuanTidakDikenal:
                satuan_rusak = str(ri.unit or '(kosong)')
                break
            nama = ins.name if ins else ri.name
            daftar_bahan.append(nama)
            volume = str(ri.unit or '').strip().lower() in dq.SATUAN_VOLUME
            nz = gizi.get(ri.ingredient_id) if ri.ingredient_id else None
            meta_komponen = dq.meta_fact(nz, konversi_volume=volume) if nz else {
                k: dq.meta_nutrien(
                    None, None, kanonik,
                    source=getattr(ins, 'source_data', None) if ins else None,
                    condition=getattr(ins, 'condition', None) if ins else None,
                    konversi_volume=volume,
                )
                for k, kanonik in dq.NUTRIEN_ENGINE.items()
            }
            varian_cocok = dq.pilih_varian_meta(
                varian.get(ri.ingredient_id or 0, []),
                condition=getattr(ins, 'condition', None) if ins else None,
                cooking_method=getattr(ri, 'cooking_method', None) or (
                    getattr(r, 'cooking_method', None)),
                basis=getattr(nz, 'basis', None) if nz else None,
            )
            bukti_ing: list[dict] = []
            for pernyataan in (getattr(ins, 'allergens', None) or []):
                token, status_alergen = core.token_alergen(pernyataan)
                for tok in token:
                    bukti_ing.append({
                        'token': tok, 'status': status_alergen,
                        'sumber': 'ingredients.allergens', 'source': None,
                        'data_status': None, 'cross_contamination_risk': None,
                    })
                if status_alergen == 'belum_diketahui' and not token:
                    bukti_ing.append({
                        'token': None, 'status': 'belum_diketahui',
                        'sumber': 'ingredients.allergens',
                        'pernyataan': str(pernyataan),
                        'source': None, 'data_status': None,
                        'cross_contamination_risk': None,
                    })
            baris_alergen_db = alergen_db.get(ri.ingredient_id or 0, [])
            for a in baris_alergen_db:
                bukti_ing.append({
                    'token': a.token, 'status': a.status,
                    'sumber': 'ingredient_allergens',
                    'source': a.source, 'data_status': a.data_status,
                    'cross_contamination_risk': a.cross_contamination_risk,
                })
                if a.status == 'belum_diketahui':
                    bukti_ada_status_unknown = True
                elif a.status == 'kandidat':
                    bukti_ada_status_kandidat = True
            if not bukti_ing:
                bahan_alergen_tanpa_bukti += 1
            for item_bukti in bukti_ing:
                bukti_alergen.append({
                    'ingredient_id': ri.ingredient_id, 'nama_bahan': nama,
                    **item_bukti,
                })
            lm = lokal_meta.get(ri.ingredient_id or 0) or {}
            mm = musim_meta.get(ri.ingredient_id or 0) or {}
            if lm.get('sumber'):
                sumber_lokal.add(lm['sumber'])
            if lm.get('data_status'):
                status_lokal.add(lm['data_status'])
            if mm.get('sumber'):
                sumber_musim.update(mm['sumber'])
            if mm.get('data_status'):
                status_musim.add(mm['data_status'])
            bagian.append({
                'nama_bahan': nama,
                'ingredient_id': ri.ingredient_id,
                'gram': gram / porsi,
                # Metadata aditif; angka gram/gizi lama tidak berubah.
                'satuan': ri.unit,
                'konversi_volume_1_1': volume,
                'data_status': getattr(ins, 'data_status', None) if ins else None,
                'source_data': getattr(ins, 'source_data', None) if ins else None,
                'condition': getattr(ins, 'condition', None) if ins else None,
                'identity_status': getattr(ins, 'identity_status', None) if ins else None,
                'density_g_per_ml': (
                    float(ins.density_g_per_ml)
                    if ins and ins.density_g_per_ml is not None else None
                ),
                'basis': getattr(nz, 'basis', None) if nz else None,
                'estimation_method': (
                    getattr(nz, 'estimation_method', None) if nz else None),
                'source': getattr(nz, 'source', None) if nz else None,
                'value_status': getattr(nz, 'value_status', None) if nz else None,
                'record_data_status': getattr(nz, 'data_status', None) if nz else None,
                'ri_data_status': getattr(ri, 'data_status', None),
                'cooking_method': getattr(ri, 'cooking_method', None),
                'gizi_meta': meta_komponen,
                'varian_terpilih': varian_cocok,
                'alergen_bukti': bukti_ing,
                'ketersediaan_lokal': lm,
                'ketersediaan_musim': mm,
            })
            for k_engine, meta_satu in meta_komponen.items():
                meta_nutrien_komponen[k_engine].append(meta_satu)
                komponen_per_nutrien[k_engine].append({
                    'ingredient_id': ri.ingredient_id,
                    'nama_bahan': nama,
                    'status': meta_satu.get('status'),
                    'source': meta_satu.get('source'),
                    'source_ref': meta_satu.get('source_ref'),
                    'source_url': meta_satu.get('source_url'),
                    'estimation_method': meta_satu.get('estimation_method'),
                    'condition': meta_satu.get('condition'),
                    'basis': meta_satu.get('basis'),
                    'record_data_status': meta_satu.get('record_data_status'),
                    'konversi_volume_1_1': meta_satu.get('konversi_volume_1_1', False),
                })
            if ins is not None and ri.ingredient_id not in harga:
                tanpa_harga.add(nama)
            if ins and ins.mbg_slot:
                slot_dasar = ins.mbg_slot.value
                gram_slot += gram
                slot.add(slot_dasar)
                w_lokal += gram * (lokal.get(ins.id, SKOR_LOKAL_BAKU)
                                   if ins.is_local or ins.id in lokal else SKOR_LOKAL_BAKU)
                w_musim += gram * musim.get(ins.id, SKOR_MUSIM_BAKU)
            if ins and ins.allergens:
                for pernyataan in ins.allergens:
                    token, status_alergen = core.token_alergen(pernyataan)
                    alergen |= set(token)
                    if status_alergen == 'belum_pasti':
                        alergen_pasti = False
                    elif status_alergen == 'belum_diketahui':
                        alergen_belum_diketahui = True
            if nz is None:
                hilang |= set(GIZI_KUNCI)
                continue
            f = gram / 100.0
            for kunci, nilai in (
                ('kalori', nz.calories), ('protein', nz.protein),
                ('lemak', nz.fat), ('karbohidrat', nz.carbs),
                ('serat', nz.fiber), ('gula_g', nz.sugar_g),
                ('natrium_mg', nz.sodium_mg), ('kalsium_mg', nz.calcium_mg),
                ('besi_mg', nz.iron_mg), ('vitamin_a_mcg', nz.vitamin_a_mcg),
                ('vitamin_c_mg', nz.vitamin_c_mg),
            ):
                if nilai is None:
                    hilang.add(kunci)
                else:
                    akum[kunci] += float(nilai) * f
            bdd = float(nz.bdd_percent) / 100.0 if nz.bdd_percent is not None else None
            hp = harga.get(ri.ingredient_id)
            if hp and bdd is not None:
                akum['biaya'] += (gram / (bdd or 1.0)) / 1000.0 * hp
        if satuan_rusak is not None:
            menu_tidak_valid.append({'recipe_id': r.id, 'nama': r.name,
                                     'satuan': satuan_rusak})
            continue
        gizi_meta = {}
        for k_engine in dq.NUTRIEN_ENGINE:
            nilai_menu = None if k_engine in hilang else float(akum[k_engine] / porsi)
            gizi_meta[k_engine] = dq.agregasi_nutrien(
                meta_nutrien_komponen.get(k_engine, []),
                nilai=nilai_menu,
                komponen=komponen_per_nutrien.get(k_engine, []),
            )
        if bahan_alergen_tanpa_bukti or alergen_belum_diketahui or bukti_ada_status_unknown:
            status_alergen_menu = 'belum_diketahui'
        elif not alergen_pasti or bukti_ada_status_kandidat:
            status_alergen_menu = 'belum_pasti'
        else:
            status_alergen_menu = 'diketahui' if bukti_alergen or not daftar_bahan else 'belum_diketahui'
        alergen_meta = {
            'status': status_alergen_menu,
            'bukti': bukti_alergen,
            'bahan_tanpa_bukti': bahan_alergen_tanpa_bukti,
            'jumlah_bahan': len(daftar_bahan),
            'catatan': (
                'Bukti alergen dari ingredients.allergens dan ingredient_allergens; '
                'daftar kosong/tanpa bukti tidak berarti bebas alergen.'
            ),
        }
        ketersediaan_meta = {
            'lokal': {
                'sumber': sorted(sumber_lokal),
                'data_status': dq.status_agregat(status_lokal) if status_lokal else 'unknown',
                'skor': (w_lokal / gram_slot) if gram_slot else SKOR_LOKAL_BAKU,
                'terpisah_dari_kualitas_gizi': True,
            },
            'musim': {
                'sumber': sorted(sumber_musim),
                'data_status': dq.status_agregat(status_musim) if status_musim else 'unknown',
                'skor': (w_musim / gram_slot) if gram_slot else SKOR_MUSIM_BAKU,
                'terpisah_dari_kualitas_gizi': True,
            },
        }
        bdd_nilai = [float(gizi[ri.ingredient_id].bdd_percent)
                     for ri in komposisi.get(r.id, [])
                     if ri.ingredient_id in gizi and gizi[ri.ingredient_id].bdd_percent is not None]
        sumber_meta = {
            'data_status': getattr(r, 'data_status', None),
            'source_recipe': getattr(r, 'source_recipe', None),
            'cooking_method': getattr(r, 'cooking_method', None),
            'net_weight_g': getattr(r, 'net_weight_g', None),
            'cooked_weight_g': getattr(r, 'cooked_weight_g', None),
            'portion_weight_g': getattr(r, 'portion_weight_g', None),
            'bdd_percent': bdd_nilai[0] if bdd_nilai else None,
            'bdd_default_100': bool(bdd_nilai) and all(v == 100.0 for v in bdd_nilai),
            'catatan_bdd': (
                'bdd_percent NOT NULL DEFAULT 100; 100 belum tentu BDD terukur.'
            ),
        }
        menu[str(r.id)] = {
            'menu_id': str(r.id), 'kode': r.code or str(r.id),
            'nama_menu': r.name, 'tipe': r.meal_kind or 'komponen',
            'eligibility_resep': getattr(r, 'eligibility_resep', None),
            'direct_serving_category': getattr(r, 'direct_serving_category', None),
            'status_kualitas_resep_final': getattr(r, 'status_kualitas_resep_final', None),
            'slot': tuple(s for s in core.SLOT_URUTAN if s in slot),
            'kategori': (r.category.value if hasattr(r.category, 'value')
                         else str(r.category or '')),
            'bahan': daftar_bahan, 'porsi_resep': porsi,
            'gram_bahan': gram_slot,
            'kalori': akum['kalori'] / porsi, 'protein': akum['protein'] / porsi,
            'lemak': akum['lemak'] / porsi, 'karbohidrat': akum['karbohidrat'] / porsi,
            'serat': akum['serat'] / porsi, 'gula_g': akum['gula_g'] / porsi,
            'natrium_mg': akum['natrium_mg'] / porsi,
            'kalsium_mg': akum['kalsium_mg'] / porsi, 'besi_mg': akum['besi_mg'] / porsi,
            'vitamin_a_mcg': akum['vitamin_a_mcg'] / porsi,
            'vitamin_c_mg': akum['vitamin_c_mg'] / porsi,
            'biaya': akum['biaya'] / porsi,
            'skor_lokal': (w_lokal / gram_slot) if gram_slot else SKOR_LOKAL_BAKU,
            'skor_musim': (w_musim / gram_slot) if gram_slot else SKOR_MUSIM_BAKU,
            'alergen': tuple(sorted(alergen)),
            'alergen_belum_diketahui': alergen_belum_diketahui,
            'alergen_belum_pasti': not alergen_pasti,
            'gizi_tidak_tersedia': tuple(sorted(hilang)),
            'komposisi': bagian,
            'harga_lengkap': all(b not in tanpa_harga for b in daftar_bahan),
            'gizi_meta': gizi_meta,
            'alergen_meta': alergen_meta,
            'ketersediaan_meta': ketersediaan_meta,
            'sumber_meta': sumber_meta,
        }

    bahan_ringkas = {}
    for i in bahan.values():
        nz = gizi.get(i.id)
        bahan_ringkas[i.id] = {
            'nama_bahan': i.name,
            'bdd_percent': (float(nz.bdd_percent) if nz and nz.bdd_percent is not None else None),
            'harga_per_kg': harga.get(i.id),
            # Metadata aditif per bahan.
            'condition': getattr(i, 'condition', None),
            'identity_status': getattr(i, 'identity_status', None),
            'density_g_per_ml': (
                float(i.density_g_per_ml) if i.density_g_per_ml is not None else None
            ),
            'data_status': getattr(i, 'data_status', None),
            'source_data': getattr(i, 'source_data', None),
            'basis': getattr(nz, 'basis', None) if nz else None,
            'source': getattr(nz, 'source', None) if nz else None,
            'estimation_method': getattr(nz, 'estimation_method', None) if nz else None,
            'bdd_default_100': bool(nz) and nz.bdd_percent is not None and float(nz.bdd_percent) == 100.0,
            'catatan_bdd': (
                'bdd_percent NOT NULL DEFAULT 100; 100 belum tentu BDD terukur.'
            ),
            'value_status': getattr(nz, 'value_status', None) if nz else None,
            'record_data_status': getattr(nz, 'data_status', None) if nz else None,
            'gizi_meta': dq.meta_fact(nz) if nz else {},
            'alergen': list(i.allergens or []),
            'alergen_bukti': [
                {'token': a.token, 'status': a.status,
                 'cross_contamination_risk': a.cross_contamination_risk,
                 'source': a.source, 'data_status': a.data_status}
                for a in alergen_db.get(i.id, [])
            ],
            'ketersediaan_lokal': lokal_meta.get(i.id),
            'ketersediaan_musim': {
                k: v for k, v in (musim_meta.get(i.id) or {}).items()
                if k != '_status_kosong'
            } or None,
            'varian': [dq.meta_varian(v) for v in varian.get(i.id, [])],
        }

    # Ringkasan kualitas dihitung sekali di snapshot (router tidak menghitung ulang).
    jumlah_status: dict[str, int] = defaultdict(int)
    for nz in gizi.values():
        for meta in dq.meta_fact(nz).values():
            jumlah_status[meta['status']] += 1
    kualitas_meta = {
        'jumlah_nutrition_fact': len(gizi),
        'jumlah_nutrition_variant': sum(len(v) for v in varian.values()),
        'jumlah_ingredient_allergen': sum(len(v) for v in alergen_db.values()),
        'jumlah_bahan_bdd_100': sum(
            1 for nz in gizi.values() if nz.bdd_percent is not None and float(nz.bdd_percent) == 100.0
        ),
        'status_nutrien': dict(sorted(jumlah_status.items())),
        'batasan': dq.catatan_kualitas_teknis(),
        # Disalin dari data nyata, tanpa asumsi bahwa 100 = terukur.
        'bdd_default_100': True,
        'konversi_ml_gram_1_1': True,
        'varian_hanya_metadata': True,
    }

    return {
        'menu': menu,
        'bahan': bahan_ringkas,
        'akg': _akg(db),
        'antro': _antro(db),
        'bobot': _bobot(db),
        'region_id': region_id,
        'bahan_tanpa_harga': sorted(tanpa_harga),
        'satuan_tidak_dikenal': satuan_asumsi_terpakai(),
        'menu_tidak_valid': menu_tidak_valid,
        'jumlah_menu': len(menu),
        'kualitas_meta': kualitas_meta,
    }


def hitung_gizi_semua_menu(db: Session) -> int:
    """Hitung ulang `recipe_nutrition` dari bahan penyusunnya.

    Gizi per menu sengaja TIDAK dapat diedit dari halaman admin: kalau dua tempat
    bisa diubah (gizi bahan dan gizi menu), angkanya akan saling bertentangan dan
    mesin tidak jelas mengikuti yang mana. Admin mengoreksi bahan di sini, menu
    ikut berubah.
    """
    gizi = {n.ingredient_id: n for n in db.scalars(select(NutritionFact))}
    komposisi = defaultdict(list)
    for ri in db.scalars(select(RecipeIngredient)):
        komposisi[ri.recipe_id].append(ri)
    harga = _peta_harga(db)
    diperbarui = 0
    for r in db.scalars(select(Recipe)):
        porsi = _porsi(r.servings)
        t = defaultdict(float)
        hilang: set[str] = set()
        satuan_rusak = None
        for ri in komposisi.get(r.id, []):
            nz = gizi.get(ri.ingredient_id)
            if nz is None:
                hilang |= {'calories', 'protein', 'carbohydrates', 'fat', 'fiber'}
                continue
            try:
                gram = _gram(ri.quantity, ri.unit)
            except SatuanTidakDikenal:
                satuan_rusak = str(ri.unit or '(kosong)')
                break
            f = gram / 100.0
            for kunci, nilai in (('calories', nz.calories), ('protein', nz.protein),
                                 ('carbohydrates', nz.carbs), ('fat', nz.fat),
                                 ('fiber', nz.fiber)):
                if nilai is None:
                    hilang.add(kunci)
                else:
                    t[kunci] += float(nilai) * f
            bdd = float(nz.bdd_percent) / 100.0 if nz.bdd_percent is not None else None
            hp = harga.get(ri.ingredient_id)
            if hp and bdd is not None:
                t['cost'] += (gram / (bdd or 1.0)) / 1000.0 * float(hp)
        if satuan_rusak is not None:
            continue
        nilai = r.nutrition
        if nilai is None:
            from app.models.recipe import RecipeNutrition

            nilai = RecipeNutrition(recipe_id=r.id)
            r.nutrition = nilai
        # NULL tetap NULL: nilai tidak tersedia tidak ditulis sebagai 0.
        for k in ('calories', 'protein', 'carbohydrates', 'fat', 'fiber'):
            setattr(nilai, k, None if k in hilang else round(t[k] / porsi, 1))
        r.estimated_cost = round(t['cost'] / porsi)
        diperbarui += 1
    db.commit()
    return diperbarui
