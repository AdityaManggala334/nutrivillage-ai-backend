"""Tahap 0: rekam baseline SAW dan fixture golden (baca-saja).

Menulis dua berkas:
* ``tests/fixtures/saw_baseline.json``  — 5 profil × 5 skenario dari database.
* ``tests/fixtures/saw_golden.json``    — fixture sintetis untuk S9 (tanpa DB).

Tidak mengubah database, dataset, atau konfigurasi apa pun.

    DATABASE_URL=sqlite:////tmp/opencode/meal_audit.db \\
      python scripts/capture_saw_baseline.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db.session import SessionLocal  # noqa: E402
from app.schemas.recommendation import ProfilKeluargaIn  # noqa: E402
from app.services import engine_data, nutrition_core as core, recommender  # noqa: E402

FIXTURE = ROOT / 'tests' / 'fixtures'
ANGGOTA = [dict(name='Budi', age=30, gender='laki-laki', weight_kg=65,
                height_cm=170, activity_level='sedang', allergies=[])]
BUDGET = 50_000
SKENARIO = {
    'S1_3utama_0selingan': ['sarapan', 'makan_siang', 'makan_malam'],
    'S2_3utama_1selingan': ['sarapan', 'selingan_pagi', 'makan_siang', 'makan_malam'],
    'S3_3utama_2selingan': ['sarapan', 'selingan_pagi', 'makan_siang',
                            'selingan_sore', 'makan_malam'],
    'S4_2utama_1selingan': ['sarapan', 'selingan_pagi', 'makan_malam'],
    'S5_2utama_2selingan': ['sarapan', 'selingan_pagi', 'selingan_sore', 'makan_malam'],
}


def konstanta() -> dict:
    return {
        'BOBOT_GOAL': recommender.BOBOT_GOAL,
        'BOBOT_SAW_BAKU': core.BOBOT_SAW_BAKU,
        'BOBOT_MIKRO': core.BOBOT_MIKRO,
        'BATAS_LEMAK_PCT': recommender.BATAS_LEMAK_PCT,
        'BATAS_GULA_G': core.BATAS_GULA_G,
        'BATAS_NATRIUM_MG': core.BATAS_NATRIUM_MG,
        'SLOT_SHARE': core.SLOT_SHARE,
        'MEAL_SHARES': {str(k): list(v) for k, v in core.MEAL_SHARES.items()},
        'rasio_skor': {str(r): core.rasio_skor(r)
                       for r in (0.40, 0.60, 0.85, 1.00, 1.30, 1.50)},
    }


def _pool_selingan(layak):
    berlabel = [m for m in layak if m['tipe'] == 'komponen'
                and m['kategori'] in recommender.KATEGORI_SELINGAN]
    ringan = [m for m in layak if m['tipe'] == 'komponen' and m['slot']
              and set(m['slot']) <= recommender.SLOT_SELINGAN_RINGAN]
    return berlabel or ringan


def _ringkas_skor(hasil, batas=6):
    return [{'menu_id': m['menu_id'], 'nama': m['nama_menu'],
             'N': round(m['N'], 12), 'A': round(m['A'], 12),
             'M': round(m['M'], 12), 'L': round(m['L'], 12),
             'SAW': round(m['SAW'], 12),
             'rasio_kcal': round(m['rasio_kcal'], 12),
             'rasio_prot': round(m['rasio_prot'], 12)}
            for m in hasil[:batas]]


def rekam(db) -> dict:
    snap = engine_data.bangun_snapshot(db)
    profil = ProfilKeluargaIn(
        daily_budget=BUDGET, region='Kabupaten Madiun', meals_per_day=3,
        meal_slots=['sarapan', 'makan_siang', 'makan_malam'], include_susu=True,
        members=ANGGOTA)
    info = core.target_keluarga(snap, profil)
    layak = core.saring(list(snap['menu'].values()), (), ())
    profil_bobot = dict(recommender.BOBOT_GOAL)
    profil_bobot['seimbang'] = snap['bobot']

    keluaran = {'budget': BUDGET, 'faktor': round(info['faktor'], 8),
                'energi_harian': round(info['energi'], 3),
                'protein_akg': round(info['protein'], 3),
                'skenario': {}}
    for goal, bobot in profil_bobot.items():
        kandidat = layak
        if goal == 'rendah-lemak':
            kandidat = [m for m in layak
                        if m['lemak'] * 9 <= recommender.BATAS_LEMAK_PCT
                        * max(m['kalori'], 1)]
        for nama, slots in SKENARIO.items():
            andil = core.meal_shares(len(slots))
            sesi = []
            for i, slot in enumerate(slots):
                tk, tp, mikro = recommender._target_waktu(info, andil[i])
                anggaran = BUDGET * andil[i] / max(info['faktor'], 1e-6)
                dasar = {'slot': slot, 'andil': andil[i], 'bobot': bobot,
                         'tk': round(tk, 9), 'tp': round(tp, 9),
                         'anggaran': round(anggaran, 9)}
                if slot in core.SELINGAN_SLOTS:
                    pool = _pool_selingan(kandidat)
                    hasil = core.skor_slot(pool, tk, tp, mikro, anggaran,
                                           bobot, (), ())
                    dasar |= {'jenis': 'selingan', 'plafon': round(anggaran, 9),
                              'jumlah_kandidat': len(pool),
                              'ranking': _ringkas_skor(hasil)}
                else:
                    # Paket makan utama dirakit dari slot MBG, bukan nama waktu.
                    kolam = core.kolam_slot(kandidat, list(core.SLOT_URUTAN),
                                            tk, tp, mikro, anggaran, bobot, (), ())
                    komponen = {}
                    for s2 in core.SLOT_URUTAN:
                        ranked, tk_s, tp_s, bahan = kolam[s2]
                        komponen[s2] = {
                            'tk_s': round(tk_s, 9), 'tp_s': round(tp_s, 9),
                            'plafon': round(anggaran * core.SLOT_SHARE[s2]['biaya'], 9),
                            'jumlah_kandidat': len(bahan),
                            'ranking': _ringkas_skor(ranked)}
                    dasar |= {'jenis': 'utama', 'komponen': komponen}
                sesi.append(dasar)
            keluaran['skenario'][f'{goal}|{nama}'] = sesi
    return keluaran


#: Kandidat sintetis untuk S9 — deterministik, tidak bergantung database.
GOLDEN_KANDIDAT = [
    dict(menu_id='G1', nama_menu='Kandidat 1', kalori=300, protein=12,
         biaya=8000, skor_musim=0.80, skor_lokal=0.90, kalsium_mg=120,
         besi_mg=2.0, vitamin_a_mcg=300, vitamin_c_mg=15, gula_g=2, natrium_mg=200),
    dict(menu_id='G2', nama_menu='Kandidat 2', kalori=260, protein=18,
         biaya=9500, skor_musim=0.60, skor_lokal=0.50, kalsium_mg=200,
         besi_mg=3.0, vitamin_a_mcg=150, vitamin_c_mg=25, gula_g=1, natrium_mg=150),
    dict(menu_id='G3', nama_menu='Kandidat 3', kalori=340, protein=9,
         biaya=6000, skor_musim=0.40, skor_lokal=0.70, kalsium_mg=80,
         besi_mg=1.2, vitamin_a_mcg=90, vitamin_c_mg=8, gula_g=6, natrium_mg=500),
    dict(menu_id='G4', nama_menu='Kandidat 4', kalori=210, protein=22,
         biaya=11000, skor_musim=0.95, skor_lokal=0.30, kalsium_mg=250,
         besi_mg=4.0, vitamin_a_mcg=400, vitamin_c_mg=30, gula_g=0, natrium_mg=120),
    dict(menu_id='G5', nama_menu='Kandidat 5', kalori=300, protein=12,
         biaya=8000, skor_musim=0.80, skor_lokal=0.90, kalsium_mg=120,
         besi_mg=2.0, vitamin_a_mcg=300, vitamin_c_mg=15, gula_g=2, natrium_mg=200),
]


def golden(snap_bobot: dict) -> dict:
    """Fixture S9: input tetap, skor penuh, urutan, bobot per profil."""
    tk, tp = 300.0, 12.0
    mikro = {'kalsium_mg': 300.0, 'besi_mg': 4.0,
             'vitamin_a_mcg': 400.0, 'vitamin_c_mg': 30.0}
    plafon = 12_000.0
    profil = {'seimbang': snap_bobot, **recommender.BOBOT_GOAL}
    keluaran = {'input': {'tk': tk, 'tp': tp, 'plafon': plafon, 'mikro': mikro},
                'kandidat': GOLDEN_KANDIDAT, 'profil': {}}
    for nama, bobot in profil.items():
        hasil = core.skor_slot([dict(k) for k in GOLDEN_KANDIDAT],
                               tk, tp, mikro, plafon, bobot, (), ())
        keluaran['profil'][nama] = {'bobot': bobot, 'ranking': _ringkas_skor(hasil, 10)}
    return keluaran


def main() -> int:
    FIXTURE.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        snap = engine_data.bangun_snapshot(db)
        baseline = {
            'captured_at': datetime.now(timezone.utc).isoformat(),
            'sumber': 'database development (baca-saja)',
            'jumlah_menu': snap['jumlah_menu'],
            'konstanta': konstanta(),
            'hasil': rekam(db),
        }
        g = {'generated_at': baseline['captured_at'],
             'catatan': 'Fixtures sintetis. Jangan diperbarui agar test lulus.',
             **golden(snap['bobot'])}
    (FIXTURE / 'saw_baseline.json').write_text(
        json.dumps(baseline, ensure_ascii=False, indent=1), encoding='utf-8')
    (FIXTURE / 'saw_golden.json').write_text(
        json.dumps(g, ensure_ascii=False, indent=1), encoding='utf-8')
    print('menu:', baseline['jumlah_menu'],
          '| skenario:', len(baseline['hasil']['skenario']),
          '| profil golden:', len(g['profil']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
