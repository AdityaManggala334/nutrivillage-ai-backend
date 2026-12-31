"""Layanan rekomendasi: mengubah permintaan pengguna menjadi paket makan.

Alur satu arah:

    permintaan -> snapshot basis data (engine_data) -> aturan gizi & skoring
    (nutrition_core) -> respons

Fungsi di sini tidak menulis basis data; penyimpanan riwayat dilakukan router.
Dengan begitu hasil selalu dapat direproduksi dari data yang sama.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Ingredient
from app.schemas.recommendation import (
    DaftarBelanja, DaftarBelanjaBaris, ProfilKeluargaIn, ProfilSekolahIn,
)
from app.services import data_quality as dq
from app.services import engine_data, nutrition_core as core

#: FR-03: tujuan gizi mengubah bobot SAW; rendah-lemak menyaring lemak.
#: N = nutrisi, A = anggaran, M = musim, L = pangan lokal. Setiap baris
#: berjumlah 1,0. Duplikat tampilan ada di web-next/src/lib/constants.ts
#: (GOAL_WEIGHTS) — ubah keduanya bersamaan.
#: `seimbang` sengaja tidak ada di sini: bobotnya tetap dari SystemConfig
#: (bawaan admin 40/30/15/15) agar halaman admin tetap bisa menyetelnya.
BOBOT_GOAL = {
    'hemat': {'N': 0.30, 'A': 0.40, 'M': 0.15, 'L': 0.15},
    'tinggi-protein': {'N': 0.50, 'A': 0.20, 'M': 0.15, 'L': 0.15},
    'rendah-lemak': {'N': 0.45, 'A': 0.25, 'M': 0.15, 'L': 0.15},
    'pangan-lokal': {'N': 0.30, 'A': 0.20, 'M': 0.15, 'L': 0.35},
}
BATAS_LEMAK_PCT = 0.30  # lemak maksimum 30% dari kalori menu (rendah-lemak)
WAKTU_MAKAN_LABEL_MAP = {
    'sarapan': 'Sarapan', 'selingan_pagi': 'Selingan',
    'makan_siang': 'Makan Siang', 'selingan_sore': 'Selingan',
    'makan_malam': 'Makan Malam',
}
#: Label menu yang boleh mengisi slot selingan (RecipeCategory).
KATEGORI_SELINGAN = frozenset(('Camilan', 'Minuman'))
#: Cadangan untuk data lama yang menunya belum berlabel Camilan/Minuman.
SLOT_SELINGAN_RINGAN = frozenset(('buah', 'susu'))
#: Kelompok penerima manfaat SPPG -> kelompok umur acuan AKG & anggaran BGN.
SPPG_LEVEL = {
    'sd_1_3': {'age_group': '7-9 tahun', 'label': 'SD kelas 1-3'},
    'sd_4_6': {'age_group': '10-12 tahun', 'label': 'SD kelas 4-6'},
    'smp': {'age_group': '13-15 tahun', 'label': 'SMP'},
    'sma': {'age_group': '16-18 tahun', 'label': 'SMA'},
    'lainnya': {'age_group': '19-29 tahun', 'label': 'Kelompok lainnya'},
}

#: Anggaran bahan makanan per porsi menurut Peraturan BGN 13/2026.
ANGGARAN_BGN = {'sd_1_3': 8000.0, 'sd_4_6': 10000.0, 'smp': 10000.0, 'sma': 10000.0}

#: Makan siang MBG menanggung sebagian dari kebutuhan harian.
PORSI_HARIAN = 3.0



def _kandidat_ranking(snapshot: dict) -> list:
    """Gate final: hanya DEVELOPMENT_CALCULATION yang boleh memengaruhi ranking.

    Data legacy (tanpa eligibility_resep) tetap memakai perilaku lama.
    QUARANTINED sudah disaring engine_data; DISPLAY_ONLY tidak boleh ranking.
    """
    values = list(snapshot['menu'].values())
    if any(m.get('eligibility_resep') for m in values):
        return [m for m in values if m.get('eligibility_resep') == 'DEVELOPMENT_CALCULATION']
    return values

def _slot_wajib(alergi, include_susu=True):
    slots = list(core.SLOT_URUTAN)
    if not include_susu or 'susu' in alergi:
        slots.remove('susu')
    return slots


def _target_waktu(info, share):
    """Target per porsi dewasa untuk satu sesi; faktor wajib valid."""
    faktor = core.validasi_faktor(info.get('faktor'))
    return (
        info['energi'] * share / faktor,
        info['protein'] * share / faktor,
        {k: v * share / faktor for k, v in info['mikro'].items()},
    )


def _komposisi_meta(m) -> list[dict]:
    """Metadata komponen bahan untuk respons; tidak mengubah angka."""
    return [
        {
            'ingredient_id': b.get('ingredient_id'),
            'nama_bahan': b.get('nama_bahan'),
            'gram': b.get('gram'),
            'satuan': b.get('satuan'),
            'konversi_volume_1_1': b.get('konversi_volume_1_1', False),
            'data_status': b.get('data_status'),
            'source_data': b.get('source_data'),
            'condition': b.get('condition'),
            'identity_status': b.get('identity_status'),
            'density_g_per_ml': b.get('density_g_per_ml'),
            'basis': b.get('basis'),
            'estimation_method': b.get('estimation_method'),
            'source': b.get('source'),
            'record_data_status': b.get('record_data_status'),
            'cooking_method': b.get('cooking_method'),
            'gizi_meta': b.get('gizi_meta') or {},
            'varian_terpilih': b.get('varian_terpilih'),
            'alergen_bukti': b.get('alergen_bukti') or [],
            'ketersediaan_lokal': b.get('ketersediaan_lokal'),
            'ketersediaan_musim': b.get('ketersediaan_musim'),
        }
        for b in (m.get('komposisi') or [])
    ]


def _meta_dari_sumber(m, k_engine, nilai=None) -> dict:
    meta = (m.get('gizi_meta') or {}).get(k_engine)
    if isinstance(meta, dict):
        return meta
    # Snapshot uji lama tanpa metadata: status jujur default unverified.
    hilang = set(m.get('gizi_tidak_tersedia') or ())
    if nilai is None or k_engine in hilang:
        status = 'unknown'
    else:
        status = 'unverified'
    return {'value': None if status == 'unknown' else nilai, 'status': status}


def _meta_paket(paket, menu_sumber, nilai_map, kunci_daftar) -> dict:
    hasil = {}
    for k_engine in kunci_daftar:
        metas, komponen = [], []
        for p in paket:
            menu = (menu_sumber or {}).get(str(p.get('menu_id'))) or {}
            gm = (p.get('gizi_meta') or {}).get(k_engine)
            if not gm:
                gm = _meta_dari_sumber(menu, k_engine, menu.get(k_engine))
            metas.append(gm)
            komponen.append({
                'recipe_id': p.get('menu_id'),
                'nama_menu': p.get('nama_menu'),
                'status': gm.get('status'),
                'source': gm.get('source'),
                'source_ref': gm.get('source_ref'),
                'source_url': gm.get('source_url'),
                'estimation_method': gm.get('estimation_method'),
                'record_data_status': gm.get('record_data_status'),
            })
        hasil[k_engine] = dq.agregasi_nutrien(
            metas, nilai=nilai_map.get(k_engine), komponen=komponen)
    return hasil


def _item(m) -> dict:
    return {
        'slot': m['slot'], 'recipe_id': int(m['menu_id']), 'kode': m.get('kode', ''),
        'nama_menu': m['nama_menu'], 'menutup': list(m['menutup']),
        'biaya': m['biaya'], 'kalori': m['kalori'], 'protein': m['protein'],
        'kalsium_mg': m['kalsium_mg'], 'besi_mg': m['besi_mg'],
        'vitamin_a_mcg': m['vitamin_a_mcg'], 'vitamin_c_mg': m['vitamin_c_mg'],
        'gula_g': m['gula_g'], 'natrium_mg': m['natrium_mg'],
        'alergen': list(m['alergen']),
        'score_nutrition': m['skor']['N'], 'score_budget': m['skor']['A'],
        'score_seasonal': m['skor']['M'], 'score_local': m['skor']['L'],
        'score_total': m['skor']['SAW'],
        # Metadata kualitas/provenansi aditif.
        'gizi_meta': m.get('gizi_meta') or {},
        'alergen_meta': m.get('alergen_meta') or {},
        'ketersediaan_meta': m.get('ketersediaan_meta') or {},
        'sumber_meta': m.get('sumber_meta') or {},
        'komposisi_meta': _komposisi_meta(m),
    }


def _rakit_selingan(layak, anggaran, tk, tp, mikro, bobot, preferences, dipakai):
    """Selingan = satu menu ringan berlabel Camilan/Minuman, bukan paket penuh.

    Menu utama (rendang, soto, nasi pecel) tidak boleh mengisi slot selingan.
    Bila data belum punya menu berlabel, dipakai cadangan komponen buah/susu.
    Bila keduanya kosong, slot dilewati dengan catatan — bukan memaksa menu
    utama masuk atau menggagalkan seluruh rencana.
    """
    berlabel = [m for m in layak
                if m['tipe'] == 'komponen' and m['kategori'] in KATEGORI_SELINGAN]
    ringan = [m for m in layak if m['tipe'] == 'komponen'
              and m['slot'] and set(m['slot']) <= SLOT_SELINGAN_RINGAN]
    kandidat = berlabel or ringan
    if not kandidat:
        return [], {'lewati': True, 'tidak_terjangkau': False,
                    'alasan': 'belum ada menu berlabel Camilan/Minuman',
                    'slot_ditinggalkan': []}
    dinilai = core.skor_slot(kandidat, tk, tp, mikro, anggaran, bobot,
                             preferences, dipakai)
    muat = [m for m in dinilai if m['biaya'] <= anggaran]
    if not muat:
        # Jangan paksa kandidat mahal ketika tak ada yang muat plafon sesi.
        return [], {'lewati': True, 'tidak_terjangkau': True,
                    'alasan': 'tidak ada kandidat selingan yang terjangkau',
                    'slot_ditinggalkan': []}
    pilih = muat[0]
    paket = [{
        'slot': 'selingan', 'menu_id': pilih['menu_id'],
        'nama_menu': pilih['nama_menu'], 'menutup': sorted(pilih['slot']),
        'biaya': round(pilih['biaya']), 'kalori': round(pilih['kalori']),
        'protein': round(pilih['protein'], 1),
        'kalsium_mg': round(pilih['kalsium_mg']), 'besi_mg': round(pilih['besi_mg'], 1),
        'vitamin_a_mcg': round(pilih['vitamin_a_mcg']),
        'vitamin_c_mg': round(pilih['vitamin_c_mg']),
        'gula_g': round(pilih['gula_g'], 1), 'natrium_mg': round(pilih['natrium_mg']),
        'skor': {k: round(pilih[k], 3) for k in ('N', 'A', 'M', 'L', 'SAW')},
        'alergen': list(pilih['alergen']),
        'gizi_meta': pilih.get('gizi_meta') or {},
        'alergen_meta': pilih.get('alergen_meta') or {},
        'ketersediaan_meta': pilih.get('ketersediaan_meta') or {},
        'sumber_meta': pilih.get('sumber_meta') or {},
        'komposisi_meta': _komposisi_meta(pilih),
    }]
    return paket, {'slot_ditinggalkan': []}


def _paket_dengan_cadangan(layak, slots, anggaran, tk, tp, mikro, bobot,
                           mode, preferences, dipakai):
    """Coba paket lengkap; bila anggaran sempit, lepas slot opsional.

    Slot susu/buah dilepas berurutan dan dicatat di `penyesuaian`, bukan
    dihapus diam-diam. SPPG tidak memakai jalur ini.
    """
    catatan = {}
    for buang in ((), ('susu',), ('buah',), ('susu', 'buah')):
        sisa_slot = [s for s in slots if s not in buang]
        paket, _status, catatan = core.rakit_paket(
            layak, sisa_slot, anggaran, tk, tp, mikro, bobot, mode=mode,
            preferences=preferences, sudah_dipakai=dipakai)
        if paket:
            return paket, catatan, buang
    return [], catatan, ()


def _gizi_hilang(paket, menu_asal):
    hilang = set()
    for p in paket:
        menu = menu_asal.get(p.get('menu_id')) or {}
        hilang |= set(menu.get('gizi_tidak_tersedia') or ())
    return hilang


def _lengkapi_meta_ringkas(ringkas, paket, menu_sumber):
    nilai_map = {
        'kalori': ringkas.get('total_kcal'),
        'protein': ringkas.get('total_protein'),
        'gula_g': ringkas.get('gula_g'),
        'natrium_mg': ringkas.get('natrium_mg'),
    }
    ringkas = {**ringkas, 'gizi_meta': _meta_paket(
        paket, menu_sumber, nilai_map,
        ('kalori', 'protein', 'gula_g', 'natrium_mg')),
        'ketersediaan_meta': {
            'lokal': {
                'komponen': [
                    {
                        'recipe_id': p.get('menu_id'),
                        'nama_menu': p.get('nama_menu'),
                        **(p.get('ketersediaan_meta') or {}).get('lokal', {}),
                    }
                    for p in paket
                ],
            },
            'musim': {
                'komponen': [
                    {
                        'recipe_id': p.get('menu_id'),
                        'nama_menu': p.get('nama_menu'),
                        **(p.get('ketersediaan_meta') or {}).get('musim', {}),
                    }
                    for p in paket
                ],
            },
            'terpisah_dari_kualitas_gizi': True,
        }}
    return ringkas


def _ringkas_sesi(paket, cap, tk, tp, gizi_hilang, menu_sumber=None):
    ringkas = core.ringkas_paket(paket, cap, tk, tp)
    if 'kalori' in gizi_hilang:
        ringkas = {**ringkas, 'total_kcal': None, 'pct_kcal': None,
                   'gula_pct_energi': None}
    if 'protein' in gizi_hilang:
        ringkas = {**ringkas, 'total_protein': None, 'pct_protein': None}
    return _lengkapi_meta_ringkas(ringkas, paket, menu_sumber)


def _evaluasi_energi(ringkas, target_energi_kcal, faktor, lengkap):
    if not lengkap:
        return 'data_tidak_lengkap', None, None
    aktual = round(ringkas['total_kcal'] * faktor, 2)
    if aktual >= target_energi_kcal:
        return 'terpenuhi', aktual, 0.0
    shortfall = round(target_energi_kcal - aktual, 2)
    if shortfall <= 0:
        shortfall = target_energi_kcal - aktual
    return 'tidak_terpenuhi', aktual, shortfall


#: Nutrisi harian yang diagregasi. Nilai menu snapshot adalah per ekuivalen;
#: faktor keluarga diterapkan sekali setelah semua sesi dijumlahkan.
_NUTRISI_HARIAN = (
    ('energi', 'kalori', 'aktual_energi_kcal', 'status_energi'),
    ('protein', 'protein', 'aktual_protein_g', 'status_protein'),
    ('karbohidrat', 'karbohidrat', 'aktual_karbohidrat_g', 'status_karbohidrat'),
    ('lemak', 'lemak', 'aktual_lemak_g', 'status_lemak'),
    ('serat', 'serat', 'aktual_serat_g', 'status_serat'),
)


def _agregasi_nutrisi_harian(waktu_makan, snapshot, faktor, target_energi,
                             target_protein):
    """Agregasi numerik nutrisi harian dari seluruh sesi ``waktu_makan``.

    Ini BUKAN klaim gizi terverifikasi: status hanya menunjukkan kelengkapan
    nilai numerik dari snapshot yang tersedia. ``faktor`` keluarga diterapkan
    satu kali setelah total per ekuivalen seluruh sesi dijumlahkan.
    """
    faktor = core.validasi_faktor(faktor)
    total = {k: 0.0 for k, *_ in _NUTRISI_HARIAN}
    ada_data = {k: False for k, *_ in _NUTRISI_HARIAN}
    ada_hilang = {k: False for k, *_ in _NUTRISI_HARIAN}
    menu_sumber = snapshot.get('menu') or {}

    for sesi in waktu_makan or []:
        paket = sesi.get('paket') or []
        if not paket:
            # Sesi terpilih tanpa paket tidak boleh dihitung sebagai nol.
            for k, *_ in _NUTRISI_HARIAN:
                ada_hilang[k] = True
            continue
        for item in paket:
            menu = menu_sumber.get(str(item.get('recipe_id')))
            hilang_menu = set((menu or {}).get('gizi_tidak_tersedia') or ())
            for k, kunci_menu, _field, _status in _NUTRISI_HARIAN:
                nilai = (menu or {}).get(kunci_menu)
                if menu is None or nilai is None or kunci_menu in hilang_menu:
                    ada_hilang[k] = True
                else:
                    total[k] += float(nilai)
                    ada_data[k] = True

    hasil = {}
    for k, _kunci_menu, field_aktual, field_status in _NUTRISI_HARIAN:
        if not ada_data[k] and not ada_hilang[k]:
            hasil[field_aktual] = None
            hasil[field_status] = 'tidak_tersedia'
        elif ada_hilang[k]:
            # Schema saat ini tidak mengizinkan nilai parsial; NULL lebih jujur.
            hasil[field_aktual] = None
            hasil[field_status] = 'sebagian' if ada_data[k] else 'tidak_tersedia'
        else:
            hasil[field_aktual] = round(total[k] * faktor, 2)
            hasil[field_status] = 'lengkap'

    target_e = float(target_energi) if target_energi and target_energi > 0 else None
    target_p = float(target_protein) if target_protein and target_protein > 0 else None
    hasil['target_energi_harian_kcal'] = target_e
    hasil['target_protein_harian_g'] = target_p

    energi = hasil['aktual_energi_kcal']
    protein = hasil['aktual_protein_g']
    hasil['persen_energi'] = (
        round(energi / target_e * 100, 2)
        if hasil['status_energi'] == 'lengkap'
        and energi is not None and target_e is not None else None
    )
    hasil['persen_protein'] = (
        round(protein / target_p * 100, 2)
        if hasil['status_protein'] == 'lengkap'
        and protein is not None and target_p is not None else None
    )
    # Kualitas per nutrien harian: konservatif dari metadata komponen menu.
    kualitas = {}
    for k, kunci_menu, field_aktual, _field_status in _NUTRISI_HARIAN:
        metas, komponen = [], []
        for sesi in waktu_makan or []:
            paket = sesi.get('paket') or []
            if not paket:
                metas.append({'status': 'unknown'})
                komponen.append({'recipe_id': None, 'status': 'unknown',
                                 'catatan': 'sesi tanpa paket'})
                continue
            for item in paket:
                menu = menu_sumber.get(str(item.get('recipe_id')))
                gm = None
                if menu is not None:
                    gm = (menu.get('gizi_meta') or {}).get(kunci_menu)
                if not gm and item.get('gizi_meta'):
                    gm = item['gizi_meta'].get(kunci_menu)
                if not gm:
                    gm = _meta_dari_sumber(menu or {}, kunci_menu,
                                           (menu or {}).get(kunci_menu))
                metas.append(gm)
                komponen.append({
                    'recipe_id': item.get('recipe_id'),
                    'nama_menu': (menu or {}).get('nama_menu') or item.get('nama_menu'),
                    'status': gm.get('status'),
                    'source': gm.get('source'),
                    'source_ref': gm.get('source_ref'),
                    'source_url': gm.get('source_url'),
                    'estimation_method': gm.get('estimation_method'),
                })
        kualitas[field_aktual] = dq.agregasi_nutrien(
            metas, nilai=hasil.get(field_aktual), komponen=komponen)
    hasil['kualitas_gizi'] = kualitas
    return hasil


def _status_kandidat_gagal(catatan):
    if (catatan.get('minimum_dibutuhkan') is not None
            or catatan.get('tidak_terjangkau')):
        return 'tidak_ada_kandidat_terjangkau'
    return 'tidak_ada_kandidat'


def rekomendasi_keluarga(
    db: Session,
    profil: ProfilKeluargaIn,
    mode: str = 'hidangan',
    sudah_dipakai=None,
    tanpa_menu=None,
    snapshot=None,
) -> dict:
    """Rencana makan keluarga: paket per waktu makan + peringatan gizinya."""
    snapshot = snapshot or engine_data.bangun_snapshot(db, profil.region)
    alergi = core.normal_alergen(profil.alergi)
    info = core.target_keluarga(snapshot, profil)
    faktor = core.validasi_faktor(info['faktor'])
    slots = _slot_wajib(alergi, profil.include_susu)
    anggaran = info['anggaran_per_porsi']

    keluaran = {
        'status': 'ok', 'slot_wajib': slots, 'anggaran_per_porsi': anggaran,
        'waktu_makan': [], 'selingan': [], 'peringatan': [], 'penyesuaian': [],
        'anggaran_harian': profil.daily_budget,
        'target': {'energi_harian': info['energi'], 'protein_harian': info['protein'],
                   'porsi_dewasa_per_makan': info['porsi_utama'],
                   # Rata-rata per porsi dewasa (kompatibilitas API lama).
                   'energi_per_porsi': round(info['energi'] / (info['porsi_utama'] or 1), 1),
                   'protein_per_porsi': round(info['protein'] / (info['porsi_utama'] or 1), 2),
                   'andil_waktu_makan': list(info['andil']),
                   'anggota': [_gabung_antropometri(snapshot, r, a)
                               for r, a in zip(info['anggota'], profil.members)]},
        'patuh_anggaran': False, 'total_biaya_harian': 0, 'variasi': 1.0,
    }
    if snapshot['jumlah_menu'] == 0:
        keluaran |= {'status': 'infeasible',
                     'alasan': 'belum ada data menu/bahan di basis data',
                     'saran': 'jalankan scripts/import_nutrivillage_dataset.py'}
        return keluaran

    layak = core.saring(_kandidat_ranking(snapshot), alergi,
                       profil.avoided_ingredients)
    # Katalog komponen (mis. 120 hidangan Dataset V2) tidak punya menu bertipe
    # 'hidangan'. Mode hidangan otomatis turun ke komponen supaya katalog tetap
    # terpakai, bukan menghasilkan paket kosong.
    if mode == 'hidangan' and not any(m['tipe'] == 'hidangan' for m in layak):
        mode = 'komponen'
        keluaran['penyesuaian'].append(
            'Katalog tidak memuat menu bertipe hidangan; mode diturunkan ke komponen.')
    goal = getattr(profil, 'goal', 'seimbang')
    if goal == 'rendah-lemak':
        layak = [m for m in layak
                 if m['lemak'] * 9 <= BATAS_LEMAK_PCT * max(m['kalori'], 1)]
    if tanpa_menu:
        larang = {str(x) for x in tanpa_menu}
        layak = [m for m in layak if m['menu_id'] not in larang]
    bobot = BOBOT_GOAL.get(goal) or snapshot['bobot']
    dipakai, ditinggalkan = set(sudah_dipakai or ()), set()
    menu_asal = {m['menu_id']: m for m in layak}
    sesi = core.hitung_sesi(
        tuple(profil.meal_slots) or core.default_meal_slots(profil.meals_per_day))
    slot_dipakai = sesi['slots']
    share_energi = core.alokasi_sesi(slot_dipakai, core.BOBOT_ENERGI_SESI)
    share_anggaran = core.alokasi_sesi(slot_dipakai, core.BOBOT_ANGGARAN_SESI)
    budget_target = core.alokasi_anggaran_rupiah(
        profil.daily_budget, share_anggaran)
    gagal_utama = None
    total_biaya = 0
    for slot in slot_dipakai:
        share_e = share_energi[slot]
        share_a = share_anggaran[slot]
        budget_target_slot = budget_target[slot]
        cap_per_eq = budget_target_slot / faktor
        target_energi_kcal = info['energi'] * share_e
        tk, tp, mikro = _target_waktu(info, share_e)
        jenis_sesi = 'selingan' if slot in core.SELINGAN_SLOTS else 'utama'

        if jenis_sesi == 'selingan':
            paket, catatan = _rakit_selingan(
                layak, cap_per_eq, tk, tp, mikro, bobot,
                profil.preferences, dipakai)
            buang = ()
        else:
            paket, catatan, buang = _paket_dengan_cadangan(
                layak, slots, cap_per_eq, tk, tp, mikro, bobot, mode,
                profil.preferences, dipakai)

        if paket:
            if buang:
                keluaran['penyesuaian'].append(
                    f"{WAKTU_MAKAN_LABEL_MAP[slot]}: slot "
                    f"{', '.join(buang)} dilewati karena anggaran waktu makan "
                    f"tidak mencukupi paket lengkap.")
            ditinggalkan |= set((catatan or {}).get('slot_ditinggalkan') or [])
            dipakai |= {p['menu_id'] for p in paket}
            hilang = _gizi_hilang(paket, menu_asal)
            ringkas = _ringkas_sesi(paket, cap_per_eq, tk, tp, hilang,
                                    snapshot.get('menu'))
            actual_cost_slot = int(round(ringkas['total_biaya'] * faktor))
            remaining_budget_slot = budget_target_slot - actual_cost_slot
            status_anggaran = ('dalam_anggaran'
                               if actual_cost_slot <= budget_target_slot
                               else 'melebihi_anggaran')
            status_energi, aktual_energi, shortfall = _evaluasi_energi(
                ringkas, target_energi_kcal, faktor, 'kalori' not in hilang)
            total_biaya += actual_cost_slot
            entri = {
                'waktu': WAKTU_MAKAN_LABEL_MAP[slot],
                'slot': slot,
                'jenis_sesi': jenis_sesi,
                'andil': round(share_e, 3),
                'anggaran_per_porsi': cap_per_eq,
                'target_kcal': round(tk, 1), 'target_protein': round(tp, 2),
                'paket': [_item(p) for p in paket],
                'ringkas': ringkas,
                'share_energi': share_e,
                'share_anggaran': share_a,
                'target_energi_kcal': target_energi_kcal,
                'aktual_energi_kcal': aktual_energi,
                'shortfall_energi_kcal': shortfall,
                'budget_target_slot': budget_target_slot,
                'actual_cost_slot': actual_cost_slot,
                'remaining_budget_slot': remaining_budget_slot,
                'status_kandidat_slot': 'terpilih',
                'status_anggaran_slot': status_anggaran,
                'status_energi_slot': status_energi,
            }
        else:
            catatan = catatan or {}
            status_kandidat = _status_kandidat_gagal(catatan)
            if jenis_sesi == 'selingan':
                keluaran['penyesuaian'].append(
                    f"{WAKTU_MAKAN_LABEL_MAP[slot]} dilewati: "
                    f"{catatan.get('alasan', 'tidak ada menu yang muat')}.")
            elif gagal_utama is None:
                gagal_utama = (slot, catatan)
            entri = {
                'waktu': WAKTU_MAKAN_LABEL_MAP[slot],
                'slot': slot,
                'jenis_sesi': jenis_sesi,
                'andil': round(share_e, 3),
                'anggaran_per_porsi': cap_per_eq,
                'target_kcal': round(tk, 1), 'target_protein': round(tp, 2),
                'paket': [],
                'ringkas': None,
                'share_energi': share_e,
                'share_anggaran': share_a,
                'target_energi_kcal': target_energi_kcal,
                'aktual_energi_kcal': None,
                'shortfall_energi_kcal': None,
                'budget_target_slot': budget_target_slot,
                'actual_cost_slot': None,
                'remaining_budget_slot': None,
                'status_kandidat_slot': status_kandidat,
                'status_anggaran_slot': 'tidak_dievaluasi',
                'status_energi_slot': 'tidak_dievaluasi',
            }
        keluaran['waktu_makan'].append(entri)

    if ditinggalkan:
        nama = ', '.join(sorted(ditinggalkan))
        keluaran['penyesuaian'].append(
            f'Slot {nama} tidak memiliki kandidat yang lolos alergi/pantangan; '
            f'porsinya dibagi ulang ke slot lain.')
    if gagal_utama is not None:
        slot_gagal, catatan_gagal = gagal_utama
        keluaran.update({
            'status': 'infeasible',
            'alasan': catatan_gagal.get('alasan', 'tidak ada menu yang muat'),
            'saran': catatan_gagal.get('saran'),
            'minimum_dibutuhkan': catatan_gagal.get('minimum_dibutuhkan'),
            'slot_ditinggalkan': catatan_gagal.get('slot_ditinggalkan') or [],
            'peringatan': (keluaran.get('peringatan') or []) + [
                f"{WAKTU_MAKAN_LABEL_MAP[slot_gagal]}: "
                f"{catatan_gagal.get('alasan', 'anggaran tidak cukup')}"],
        })
    keluaran['total_biaya_harian'] = total_biaya
    # Kepatuhan biaya hanya dari biaya aktual sesi terpilih; kelayakan
    # rencana ditentukan status di atas (gagal sesi utama = infeasible).
    keluaran['patuh_anggaran'] = bool(
        gagal_utama is None and total_biaya <= profil.daily_budget + 1)
    semua = [p['recipe_id'] for w in keluaran['waktu_makan'] for p in w['paket']]
    keluaran['variasi'] = round(len(set(semua)) / len(semua), 3) if semua else 1.0
    if gagal_utama is None:
        keluaran['ringkasan_nutrisi_harian'] = _agregasi_nutrisi_harian(
            keluaran['waktu_makan'], snapshot, faktor,
            info['energi'], info['protein'])
    if gagal_utama is None:
        keluaran['peringatan'] = _peringatan(keluaran, info, alergi)
    return _peringatan_harga(keluaran, snapshot)


HARI_KELUARGA: tuple[str, ...] = ('senin', 'selasa', 'rabu', 'kamis', 'jumat', 'sabtu', 'minggu')
HARI_SPPG: tuple[str, ...] = ('senin', 'selasa', 'rabu', 'kamis', 'jumat')
HARI_SPPG_SABTU: tuple[str, ...] = HARI_SPPG + ('sabtu',)


def _menu_ids_keluarga(rencana: dict) -> set[str]:
    return {
        str(p['recipe_id'])
        for w in rencana.get('waktu_makan') or []
        for p in w.get('paket') or []
    }


def _cakupan_tidak_berkurang(acuan: dict, uji: dict) -> bool:
    """Paket uji harus mengisi tiap slot minimal sebanyak paket acuan."""
    if uji.get('status') != 'ok':
        return False
    jumlah_acuan = {
        w['slot']: len(w.get('paket') or [])
        for w in acuan.get('waktu_makan') or []
    }
    for w in uji.get('waktu_makan') or []:
        if len(w.get('paket') or []) < jumlah_acuan.get(w['slot'], 0):
            return False
    return True


def rekomendasi_keluarga_mingguan(
    db: Session,
    profil: ProfilKeluargaIn,
    mode: str = 'komponen',
    hari: tuple[str, ...] = HARI_KELUARGA,
) -> dict:
    """Susun rencana keluarga untuk tiap hari dalam satu pekan.

    Menu hari sebelumnya dipenalti mesin dan, bila hasilnya masih mengulang
    menu yang sama, dikeluarkan dari kandidat selama paket tetap lengkap.
    Bila kandidat tersisa tidak cukup, paket dengan penalti tetap dipakai —
    bukan paket bolong.
    """
    snapshot = engine_data.bangun_snapshot(db, profil.region)
    dipakai: set[int] = set()
    daftar = []
    for nama_hari in hari:
        dasar = rekomendasi_keluarga(
            db, profil, mode=mode, sudah_dipakai=dipakai, snapshot=snapshot
        )
        if dasar.get('status') != 'ok':
            return {
                'status': 'infeasible',
                'hari': [],
                'alasan': dasar.get('alasan'),
                'saran': dasar.get('saran'),
                'minimum_dibutuhkan': dasar.get('minimum_dibutuhkan'),
                'peringatan': list(dasar.get('peringatan') or []),
            }
        rencana = dasar
        if _menu_ids_keluarga(dasar) & dipakai:
            uji = rekomendasi_keluarga(
                db, profil, mode=mode, sudah_dipakai=dipakai,
                tanpa_menu=dipakai, snapshot=snapshot,
            )
            if _cakupan_tidak_berkurang(dasar, uji):
                rencana = uji
        dipakai |= _menu_ids_keluarga(rencana)
        daftar.append({'hari': nama_hari, 'rencana': rencana})
    semua = [
        p['recipe_id']
        for d in daftar
        for w in d['rencana'].get('waktu_makan', [])
        for p in w.get('paket', [])
    ]
    peringatan = list(dict.fromkeys(
        pesan
        for d in daftar
        for pesan in (d['rencana'].get('peringatan') or [])
    ))
    return {
        'status': 'ok',
        'hari': daftar,
        'peringatan': peringatan,
        'variasi': round(len(set(semua)) / len(semua), 3) if semua else 1.0,
    }


def _gabung_antropometri(snapshot, baris, anggota):
    """Tambahkan z-score anak (BMI untuk dewasa) pada target per anggota."""
    nilai = core.antropometri(snapshot, anggota)
    if nilai['metode'].startswith('z-score'):
        baris |= {'z_bb_u': nilai['z_bb_u'], 'z_tb_u': nilai['z_tb_u'],
                  'z_imt_u': nilai['z_imt_u']}
        baris['status_gizi'] = f"{nilai['status']} (TB/U) · {nilai['status_bb']} (BB/U)"
    else:
        baris['status_gizi'] = nilai['status']
    return baris


def _peringatan(keluaran, info, alergi):
    """Umpan balik mutu paket — kekurangan gizi harus terlihat, tidak tersembunyi."""
    pesan = []
    ringkas = [w['ringkas'] for w in keluaran['waktu_makan']
               if w.get('ringkas') is not None]
    if not ringkas:
        return pesan
    pct_k = [r['pct_kcal'] for r in ringkas if r.get('pct_kcal') is not None]
    if pct_k:
        energi = sum(pct_k) / len(pct_k)
        if energi < 80:
            pesan.append(
                f'Target energi hanya tercapai {energi:.0f}% per waktu makan. Anggaran '
                f'{keluarga_rp(keluaran["anggaran_per_porsi"])}/porsi terlalu ketat untuk '
                f'{len(info["anggota"])} anggota.')
    pct_p = [r['pct_protein'] for r in ringkas
             if r.get('pct_protein') is not None]
    if pct_p:
        protein = sum(pct_p) / len(pct_p)
        if protein < 80:
            pesan.append(f'Target protein hanya tercapai {protein:.0f}%.')
        elif protein > 160:
            pesan.append(
                f'Protein {protein:.0f}% dari target (kelebihan). Tidak berbahaya, tetapi '
                f'porsi lauk bisa diturunkan untuk menghemat anggaran.')
    gula_pct = [r['gula_pct_energi'] for r in ringkas
                if r.get('gula_pct_energi') is not None]
    if gula_pct:
        gula = sum(gula_pct) / len(gula_pct)
        if gula > 10:
            pesan.append(f'Gula {gula:.1f}% dari energi, melewati batas 10% (pedoman GGL).')
    if keluaran['variasi'] < 0.7:
        pesan.append(
            f"Variasi menu rendah: {len({p['recipe_id'] for w in keluaran['waktu_makan'] for p in w['paket']})} "
            "menu unik untuk seluruh waktu makan. Bahan yang lolos alergi terbatas.")
    if 'susu' in alergi:
        pesan.append('Slot susu dihapus karena alergi; kalsium diambil dari tahu/tempe/'
                     'teri/sayur hijau.')
    return pesan


def keluarga_rp(nilai) -> str:
    return f'Rp{int(round(nilai)):,}'.replace(',', '.')


def _peringatan_harga(keluaran, snapshot):
    tanpa = snapshot.get('bahan_tanpa_harga') or []
    if tanpa:
        keluaran['peringatan'] = (keluaran.get('peringatan') or []) + [
            f'{len(tanpa)} bahan belum punya harga terverifikasi ('
            + ', '.join(tanpa[:5]) + (', ...' if len(tanpa) > 5 else '')
            + f'). Biaya paket kemungkinan terlalu rendah — lengkapi di halaman '
              f'admin Harga.']
    satuan = snapshot.get('satuan_tidak_dikenal') or []
    if satuan:
        keluaran['peringatan'] = (keluaran.get('peringatan') or []) + [
            f'{len(satuan)} satuan bahan tidak dikenali mesin ('
            + ', '.join(satuan[:5]) + (', ...' if len(satuan) > 5 else '')
            + f') — menu terkait DITOLAK, bukan ditebak beratnya. '
              f'Perbaiki satuan di admin Bahan.']
    rusak = snapshot.get('menu_tidak_valid') or []
    if rusak:
        keluaran['peringatan'] = (keluaran.get('peringatan') or []) + [
            f'{len(rusak)} menu dilewati karena satuannya tidak dikenal ('
            + ', '.join(f"{m['nama']} [{m['satuan']}]" for m in rusak[:3])
            + (', ...' if len(rusak) > 3 else '') + ').']
    return keluaran


def rekomendasi_sppg(
    db: Session,
    sekolah: ProfilSekolahIn,
    sudah_dipakai_per_kelompok=None,
    tanpa_per_kelompok=None,
    snapshot=None,
) -> dict:
    """Rencana SPPG: paket per kelompok penerima manfaat, skala ratusan porsi."""
    snapshot = snapshot or engine_data.bangun_snapshot(db, sekolah.region)
    alergi = core.normal_alergen(sekolah.allergies)
    keluaran = {'status': 'ok', 'sekolah': sekolah.name, 'wilayah': sekolah.region,
                'alergi': alergi, 'kelompok': [], 'peringatan': [], 'total_siswa': 0,
                'total_biaya': 0}
    if snapshot['jumlah_menu'] == 0:
        return keluaran | {'status': 'infeasible',
                           'alasan': 'belum ada data menu/bahan di basis data',
                           'saran': 'jalankan scripts/import_nutrivillage_dataset.py'}

    layak = core.saring(_kandidat_ranking(snapshot), alergi)
    for idx, g in enumerate(sekolah.groups):
        acuan = SPPG_LEVEL[g.level]
        dipakai = (
            sudah_dipakai_per_kelompok[idx]
            if sudah_dipakai_per_kelompok is not None
            and idx < len(sudah_dipakai_per_kelompok)
            else set()
        )
        tanpa = (
            tanpa_per_kelompok[idx]
            if tanpa_per_kelompok is not None
            and idx < len(tanpa_per_kelompok)
            else ()
        )
        layak_kelompok = (
            [m for m in layak if m['menu_id'] not in {str(x) for x in tanpa}]
            if tanpa else layak
        )
        ak = core.baris_akg(snapshot, _contoh_umur(acuan['age_group']), 'laki-laki')
        energi_harian = float(ak.get('energi_kcal') or 0)
        protein_harian = float(ak.get('protein_g') or 0)
        anggaran = float(g.budget_per_portion or ANGGARAN_BGN.get(g.level, 10000.0))
        tk = energi_harian / PORSI_HARIAN
        tp = protein_harian / PORSI_HARIAN
        mikro = {k: float(ak.get(core_key) or 0) / PORSI_HARIAN for k, core_key in (
            ('kalsium_mg', 'kalsium_mg'), ('besi_mg', 'besi_mg'),
            ('vitamin_a_mcg', 'vitamin_a_mcg'), ('vitamin_c_mg', 'vitamin_c_mg'))}
        slots = _slot_wajib(alergi, include_susu=True)

        paket, status, catatan = core.rakit_paket(
            layak_kelompok, slots, anggaran, tk, tp, mikro, snapshot['bobot'],
            mode='komponen', preferences=(), sudah_dipakai=dipakai)
        baris = {'level': g.level, 'label': acuan['label'], 'siswa': g.student_count,
                 'anggaran_per_porsi': anggaran, 'target_kcal': round(tk, 1),
                 'target_protein': round(tp, 2),
                 'minimum_dibutuhkan': catatan.get('minimum_dibutuhkan')}
        keluaran['total_siswa'] += g.student_count
        if status != 'ok':
            keluaran['peringatan'].append(
                f"{acuan['label']}: {status} — {catatan['alasan']} "
                f"(butuh minimum {keluarga_rp(catatan.get('minimum_dibutuhkan') or 0)}"
                f"/porsi pada anggaran {keluarga_rp(anggaran)})")
            baris |= {'paket': [], 'ringkas': None, 'biaya_batch': 0,
                      'anggaran_batch': round(anggaran * g.student_count),
                      'status': status,
                      'minimum_dibutuhkan': catatan.get('minimum_dibutuhkan')}
            keluaran['kelompok'].append(baris)
            continue
        dipakai.update(p['menu_id'] for p in paket)
        ringkas = _lengkapi_meta_ringkas(
            core.ringkas_paket(paket, anggaran, tk, tp), paket,
            snapshot.get('menu'))
        baris |= {'paket': [_item(p) for p in paket], 'ringkas': ringkas,
                  'biaya_batch': round(ringkas['total_biaya'] * g.student_count),
                  'anggaran_batch': round(anggaran * g.student_count), 'status': 'ok'}
        if catatan.get('slot_ditinggalkan'):
            keluaran['peringatan'].append(
                f"{acuan['label']}: slot "
                f"{', '.join(catatan['slot_ditinggalkan'])} tidak punya kandidat "
                f"yang lolos alergi; porsinya dibagi ulang.")
        keluaran['total_biaya'] += baris['biaya_batch']
        keluaran['kelompok'].append(baris)

    if not any(k['status'] == 'ok' for k in keluaran['kelompok']):
        keluaran['status'] = 'infeasible'
        keluaran['alasan'] = 'tidak ada kelompok yang dapat dipenuhi pada anggarannya'
    return _peringatan_harga(keluaran, snapshot)


def _cakupan_sppg_ok(acuan: dict, uji: dict) -> bool:
    if uji.get('status') != 'ok':
        return False
    acuan_kel = acuan.get('kelompok') or []
    kelompok = uji.get('kelompok') or []
    if len(kelompok) < len(acuan_kel):
        return False
    for i, baris in enumerate(acuan_kel):
        if len(kelompok[i].get('paket') or []) < len(baris.get('paket') or []):
            return False
    return True


def rekomendasi_sppg_mingguan(
    db: Session,
    sekolah: ProfilSekolahIn,
    hari: tuple[str, ...] = HARI_SPPG,
) -> dict:
    """Susun paket MBG harian dengan variasi menu; `hari` mengikuti jadwal sekolah."""
    snapshot = engine_data.bangun_snapshot(db, sekolah.region)
    dipakai = [set() for _ in sekolah.groups]
    daftar = []
    for nama_hari in hari:
        dasar = rekomendasi_sppg(
            db, sekolah,
            sudah_dipakai_per_kelompok=[set(s) for s in dipakai],
            snapshot=snapshot,
        )
        if dasar.get('status') != 'ok':
            kelompok = dasar.get('kelompok') or []
            minimum = next(
                (k.get('minimum_dibutuhkan') for k in kelompok
                 if k.get('minimum_dibutuhkan') is not None),
                None,
            )
            return {
                'status': 'infeasible',
                'hari': [],
                'alasan': dasar.get('alasan'),
                'saran': dasar.get('saran'),
                'minimum_dibutuhkan': minimum,
                'peringatan': list(dasar.get('peringatan') or []),
            }
        rencana = dasar
        ulang = any(
            ({str(p['recipe_id']) for p in (kel.get('paket') or [])} & dipakai[i])
            for i, kel in enumerate(dasar.get('kelompok') or [])
        )
        if ulang:
            uji = rekomendasi_sppg(
                db, sekolah,
                sudah_dipakai_per_kelompok=[set(s) for s in dipakai],
                tanpa_per_kelompok=[set(s) for s in dipakai],
                snapshot=snapshot,
            )
            if _cakupan_sppg_ok(dasar, uji):
                rencana = uji
        for idx, kel in enumerate(rencana.get('kelompok') or []):
            for p in kel.get('paket') or []:
                dipakai[idx].add(str(p['recipe_id']))
        daftar.append({'hari': nama_hari, 'rencana': rencana})
    peringatan = list(dict.fromkeys(
        pesan
        for d in daftar
        for pesan in (d['rencana'].get('peringatan') or [])
    ))
    return {'status': 'ok', 'hari': daftar, 'peringatan': peringatan}


def _contoh_umur(kelompok):
    """Ambil umur tengah kelompok AKG untuk pencarian baris acuan."""
    for lo, hi, label in core.KELOMPOK_UMUR:
        if label == kelompok:
            return (lo + hi) // 2 if hi < 200 else 85
    return 25


def belanja_keluarga(db: Session, profil: ProfilKeluargaIn,
                     rencana: dict | None = None) -> DaftarBelanja:
    """Kebutuhan bahan mentah, diskalakan faktor ekuivalen keluarga.

    Gram bahan tiap sesi adalah porsi per ekuivalen; seluruh sesi dijumlahkan
    lalu dikalikan faktor keluarga sekali. ``faktor_porsi`` pada respons adalah
    faktor ekuivalen keluarga tersebut (bukan faktor dikali jumlah makan utama).
    Gram bahan dibagi BDD karena harga pasar berlaku untuk berat kotor.
    """
    snapshot = engine_data.bangun_snapshot(db, profil.region)
    rencana = rencana or rekomendasi_keluarga(db, profil)
    info = core.target_keluarga(snapshot, profil)
    faktor = core.validasi_faktor(info['faktor'])
    total = defaultdict(lambda: [0.0, 0.0])
    peringatan = []
    untuk = [p for w in rencana.get('waktu_makan', []) for p in w['paket']]
    untuk += [{'recipe_id': s['recipe_id'], 'slot': s.get('slot', 'buah')}
              for s in rencana.get('selingan', [])]
    for item in untuk:
        menu = snapshot['menu'].get(str(item['recipe_id']))
        if not menu:
            continue
        for bagian in menu['komposisi']:
            b = snapshot['bahan'].get(bagian['ingredient_id']) or {}
            bdd = (float(b.get('bdd_percent') or 100) / 100.0) or 1.0
            gram_kotor = bagian['gram'] * faktor / bdd
            hp = b.get('harga_per_kg')
            kunci = (bagian['ingredient_id'], bagian['nama_bahan'])
            total[kunci][0] += gram_kotor
            total[kunci][1] += (gram_kotor / 1000.0 * float(hp)) if hp else 0.0
            if not hp:
                peringatan.append(bagian['nama_bahan'])
    kategori_bahan = {
        i.id: i.category for i in db.scalars(select(Ingredient)).all()
    }
    baris = [DaftarBelanjaBaris(
        ingredient_id=k[0], nama_bahan=k[1],
        kategori=kategori_bahan.get(k[0]) if k[0] is not None else None,
        gram=round(v[0], 1), kg=round(v[0] / 1000.0, 3), biaya=round(v[1]))
        for k, v in sorted(total.items(), key=lambda x: -x[1][1])]
    return DaftarBelanja(
        label='Satu hari (seluruh waktu makan)', faktor_porsi=round(faktor, 2), baris=baris,
        total_biaya=round(sum(b.biaya for b in baris)),
        peringatan=sorted(set(f'Harga belum tersedia untuk: {p}' for p in peringatan)))
