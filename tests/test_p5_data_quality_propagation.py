"""Uji propagasi metadata kualitas data (Stage 5B.2A.2.5)."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.catalog import (
    Ingredient, IngredientAllergen, LocalAvailability, LocalProductionRecord, NutritionFact,
    NutritionVariant, Region, SeasonalAvailability,
)
from app.models.content import FoodSafetyInfo
from app.models.enums import (
    IngredientCategory, LocalLevel, MbgSlot, PriceSourceType, PriceStatus,
    RecipeCategory, SeasonalStatus,
)
from app.models.planning import SystemConfig
from app.models.price import Price, PriceHistory
from app.models.recipe import (
    Recipe, RecipeIngredient, RecipeNutrition, recipe_food_safety,
)
from app.models.standard import AnthropometryStandard, NutritionStandard
from app.models.final_dataset import (
    AllergenFinalEvidence, FinalIngredientAttributes, NutritionAttributeStatus,
    SeasonalEvidence,
)
from app.schemas.master import NutritionFactIn, NutritionGridUpdate
from app.schemas.recommendation import (
    ItemPaket, ProfilKeluargaIn, RingkasanNutrisiHarian,
)
from app.services import data_quality as dq
from app.services import engine_data, llm, recommender
from app.services import nutrition_status as ns

TABEL = [
    Region, Ingredient, IngredientAllergen, NutritionFact, NutritionVariant,
    Price, PriceHistory, Recipe, RecipeIngredient, RecipeNutrition,
    SeasonalAvailability, LocalAvailability, NutritionStandard,
    AnthropometryStandard, SystemConfig, FoodSafetyInfo, recipe_food_safety,
    FinalIngredientAttributes, NutritionAttributeStatus, AllergenFinalEvidence,
    SeasonalEvidence, LocalProductionRecord,
]


@pytest.fixture()
def db():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(
        engine,
        tables=[t if isinstance(t, Table) else t.__table__ for t in TABEL],
    )
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with Session() as session:
        yield session


def _lengkapi_bahan(db, *, kode='B1', nama='Beras Uji', slot=MbgSlot.POKOK,
                    unit_ri='g', allergens=None, condition='mentah',
                    verified_calories=False):
    ins = Ingredient(
        code=kode, name=nama, category=IngredientCategory.POKOK, unit='kg',
        mbg_slot=slot, allergens=list(allergens or []),
        condition=condition, identity_status='jelas', data_status='unverified',
        source_data='dataset-uji',
    )
    db.add(ins)
    db.flush()
    vs = None
    if verified_calories:
        vs = {'calories': {
            'status': 'verified', 'source_ref': 'TKPI-2017-001',
        }}
    fact = NutritionFact(
        ingredient_id=ins.id, calories=360, protein=7, carbs=79, fat=1,
        fiber=1, bdd_percent=100, calcium_mg=10, iron_mg=1,
        vitamin_a_mcg=0, vitamin_c_mg=0, sugar_g=0, sodium_mg=1,
        source='TKPI Uji', basis='100 g', condition=condition,
        data_status='unverified', value_status=vs,
    )
    db.add(fact)
    db.add(Price(
        ingredient_id=ins.id, price=15000, unit='kg',
        recorded_date=date(2026, 12, 1), source_type=PriceSourceType.MANUAL,
        source='pasar uji', status=PriceStatus.APPROVED,
    ))
    resep = Recipe(
        code=f'R-{kode}', name=f'Menu {nama}', category=RecipeCategory.LAUK,
        servings=1, meal_kind='komponen', data_status='unverified',
        source_recipe='resep uji',
    )
    db.add(resep)
    db.flush()
    db.add(RecipeIngredient(
        recipe_id=resep.id, ingredient_id=ins.id, name=nama,
        quantity=100, unit=unit_ri, cooking_method='kukus',
        data_status='unverified',
    ))
    db.add(RecipeNutrition(recipe_id=resep.id, calories=360, protein=7,
                           carbohydrates=79, fat=1, fiber=1))
    db.flush()
    return ins, fact, resep


def _menu(db, resep_id):
    snap = engine_data.bangun_snapshot(db)
    return snap, snap['menu'][str(resep_id)]


# ----------------------------------------------------------- agregasi ketat
def test_agregasi_konservatif_tidak_pernah_mengklaim_verified_tanpa_bukti():
    assert dq.status_agregat(['verified', 'verified']) == 'verified'
    assert dq.status_agregat(['verified', 'reviewed']) == 'reviewed'
    assert dq.status_agregat(['verified', 'estimated']) == 'estimated'
    assert dq.status_agregat(['verified', 'unverified']) == 'unverified'
    assert dq.status_agregat(['verified', 'unknown']) == 'unknown'
    assert dq.status_agregat(['unknown', 'not_available']) == 'unknown'
    assert dq.status_agregat(['not_available', 'not_available']) == 'not_available'
    assert dq.status_agregat([]) == 'not_available'


def test_snapshot_mempropagasi_metadata_per_nutrien_tanpa_mengubah_angka(db):
    ins, fact, resep = _lengkapi_bahan(db, verified_calories=True)
    ins2, fact2, _ = _lengkapi_bahan(
        db, kode='B2', nama='Tempe Uji', slot=MbgSlot.NABATI,
        allergens=['kedelai'])
    db.add(RecipeIngredient(
        recipe_id=resep.id, ingredient_id=ins2.id, name=ins2.name,
        quantity=50, unit='g',
    ))
    db.commit()

    snap, menu = _menu(db, resep.id)
    # Angka lama tidak berubah: 360*1 + 360*0.5 = 540 kkal.
    assert menu['kalori'] == pytest.approx(540.0)
    assert menu['protein'] == pytest.approx(10.5)
    # Kalori: satu verified, satu unverified -> konservatif unverified.
    kal = menu['gizi_meta']['kalori']
    assert kal['status'] == 'unverified'
    assert kal['value'] == pytest.approx(540.0)
    assert len(kal['komponen']) == 2
    assert {k['status'] for k in kal['komponen']} == {'verified', 'unverified'}
    assert menu['gizi_meta']['protein']['status'] == 'unverified'
    assert menu['sumber_meta']['source_recipe'] == 'resep uji'
    assert menu['sumber_meta']['bdd_default_100'] is True
    assert snap['kualitas_meta']['bdd_default_100'] is True
    assert any('BDD' in n for n in snap['kualitas_meta']['batasan'])

    # Semua komponen verified -> aggregate boleh verified (bukti ada).
    fact.value_status = {'calories': {
        'status': 'verified', 'source_ref': 'TKPI-2017-001'}}
    fact2.value_status = {'calories': {
        'status': 'verified', 'source_ref': 'TKPI-2017-002'}}
    db.commit()
    _, menu2 = _menu(db, resep.id)
    assert menu2['gizi_meta']['kalori']['status'] == 'verified'
    assert menu2['gizi_meta']['kalori']['value'] == pytest.approx(540.0)
    assert menu2['kalori'] == pytest.approx(540.0)


def test_nilai_hilang_tidak_menjadi_verified_atau_nol(db):
    ins, fact, resep = _lengkapi_bahan(db, verified_calories=True)
    fact.protein = None
    db.commit()
    _, menu = _menu(db, resep.id)
    protein = menu['gizi_meta']['protein']
    assert protein['status'] in ('unknown', 'not_available')
    assert protein['value'] is None
    assert 'protein' in menu['gizi_tidak_tersedia']


def test_konversi_volume_1_1_tidak_dilabeli_verified(db):
    ins, fact, resep = _lengkapi_bahan(
        db, unit_ri='ml', verified_calories=True)
    db.commit()
    _, menu = _menu(db, resep.id)
    kal = menu['gizi_meta']['kalori']
    assert kal['status'] != 'verified'
    assert kal['konversi_volume_1_1'] is True
    # Angka tetap 360 kkal (rumus konversi tidak diubah).
    assert menu['kalori'] == pytest.approx(360.0)
    komp = menu['komposisi'][0]
    assert komp['konversi_volume_1_1'] is True
    assert komp['gizi_meta']['kalori']['status'] != 'verified'


def test_varian_hanya_dipilih_metadata_bila_kondisi_dan_basis_cocok(db):
    ins, fact, resep = _lengkapi_bahan(db, condition='mentah')
    varian = NutritionVariant(
        ingredient_id=ins.id, variant_key='raw', condition_source='mentah',
        basis='100 g', source='USDA', source_ref='USDA-1',
        source_url='https://example.org/usda-1', source_priority=10,
        data_status='verified', value_status={'calories': {
            'status': 'verified', 'source_ref': 'USDA-1'}},
        calories=999, protein=1, carbs=1, fat=1, fiber=1,
        identity_key='varian-raw-uji',
    )
    db.add(varian)
    db.commit()
    snap, menu = _menu(db, resep.id)
    # Angka mesin tetap memakai nutrition_facts default, bukan varian.
    assert menu['kalori'] == pytest.approx(360.0)
    komp = menu['komposisi'][0]
    assert komp['varian_terpilih']['variant_key'] == 'raw'
    assert komp['varian_terpilih']['nutrien']['kalori']['status'] == 'verified'
    assert snap['bahan'][ins.id]['varian'][0]['variant_key'] == 'raw'

    # Kondisi resep rebus tidak boleh memakai varian raw (tidak campur).
    ri = db.query(RecipeIngredient).filter_by(recipe_id=resep.id).one()
    ri.cooking_method = 'rebus'
    ins.condition = 'matang'
    db.commit()
    _, menu2 = _menu(db, resep.id)
    assert menu2['komposisi'][0]['varian_terpilih'] is None


def test_alergen_tanpa_bukti_bukan_klaim_bebas_alergen(db):
    ins, fact, resep = _lengkapi_bahan(db, allergens=[])
    db.commit()
    _, menu = _menu(db, resep.id)
    assert menu['alergen_meta']['status'] == 'belum_diketahui'
    assert menu['alergen_meta']['bahan_tanpa_bukti'] == 1
    # Daftar legacy kosong tetap seperti semula (tidak mengubah filter mesin).
    assert menu['alergen'] == ()

    db.add(IngredientAllergen(
        ingredient_id=ins.id, token='kedelai', status='terverifikasi',
        cross_contamination_risk='rendah', source='uji-lab',
        data_status='verified',
    ))
    db.commit()
    _, menu2 = _menu(db, resep.id)
    assert menu2['alergen_meta']['status'] == 'diketahui'
    bukti = menu2['alergen_meta']['bukti']
    assert any(b['token'] == 'kedelai' and b['source'] == 'uji-lab'
               for b in bukti)


def test_ketersediaan_lokal_musim_terpisah_dari_kualitas_gizi(db):
    ins, fact, resep = _lengkapi_bahan(db)
    region = Region(name='Kabupaten Madiun', province='Jawa Timur')
    db.add(region)
    db.flush()
    db.add(LocalAvailability(
        ingredient_id=ins.id, region_id=region.id, level=LocalLevel.AVAILABLE,
        source='dinas uji', data_status='estimated',
    ))
    db.add(SeasonalAvailability(
        ingredient_id=ins.id, month=1, status=SeasonalStatus.IN_SEASON,
        source='kalender uji', data_status='unverified',
    ))
    db.commit()
    snap, menu = _menu(db, resep.id)
    lok = menu['ketersediaan_meta']['lokal']
    mus = menu['ketersediaan_meta']['musim']
    assert lok['data_status'] == 'estimated'
    assert mus['data_status'] == 'unverified'
    assert lok['terpisah_dari_kualitas_gizi'] is True
    assert mus['terpisah_dari_kualitas_gizi'] is True
    bahan = snap['bahan'][ins.id]
    assert bahan['ketersediaan_lokal']['level'] == 'available'
    assert bahan['ketersediaan_musim']['status_ketersediaan'] == ['in_season']
    # Status gizi tidak ikut berubah karena data ketersediaan.
    assert menu['gizi_meta']['kalori']['status'] == 'unverified'


def test_item_ringkas_harian_dan_schema_additive(db):
    ins, fact, resep = _lengkapi_bahan(db, verified_calories=True)
    db.commit()
    snap, menu = _menu(db, resep.id)
    menu_item = {
        **menu, 'slot': 'pokok', 'menutup': sorted(menu['slot']),
        'biaya': round(menu['biaya']),
        'skor': {'N': 0.8, 'A': 0.5, 'M': 0.5, 'L': 0.5, 'SAW': 0.7},
    }
    item = recommender._item(menu_item)
    assert item['gizi_meta']['kalori']['status'] == 'verified'
    assert item['alergen_meta']['status'] == 'belum_diketahui'
    assert item['ketersediaan_meta']['lokal']['terpisah_dari_kualitas_gizi']
    assert item['komposisi_meta'][0]['nama_bahan'] == ins.name
    # Schema menerima field tambahan dan payload lama tanpa field tetap valid.
    ItemPaket.model_validate(item)
    lama = {k: item[k] for k in (
        'slot', 'recipe_id', 'kode', 'nama_menu', 'menutup', 'biaya',
        'kalori', 'protein', 'kalsium_mg', 'besi_mg', 'vitamin_a_mcg',
        'vitamin_c_mcg' if False else 'vitamin_c_mg', 'gula_g', 'natrium_mg',
        'alergen', 'score_nutrition', 'score_budget', 'score_seasonal',
        'score_local', 'score_total')}
    assert ItemPaket.model_validate(lama).gizi_meta == {}

    ringkas = recommender._ringkas_sesi(
        [menu_item], 10_000, 500, 20, set(), snap['menu'])
    assert ringkas['gizi_meta']['kalori']['status'] == 'verified'
    assert ringkas['gizi_meta']['kalori']['value'] == pytest.approx(
        ringkas['total_kcal'])

    sesi = {'slot': 'sarapan', 'paket': [item]}
    harian = recommender._agregasi_nutrisi_harian(
        [sesi], snap, 1.0, 2000, 60)
    assert harian['kualitas_gizi']['aktual_energi_kcal']['status'] == 'verified'
    RingkasanNutrisiHarian(**harian)


def test_api_meta_memuat_metadata_kualitas_tanpa_menghitung_ulang(db):
    _lengkapi_bahan(db)
    db.commit()
    from app.routers.recommendations import meta

    hasil = meta(db=db)
    assert hasil['kualitas_meta']['bdd_default_100'] is True
    assert hasil['kualitas_meta']['konversi_ml_gram_1_1'] is True
    assert hasil['kualitas_meta']['batasan']


def test_lengkap_resep_publik_mempropagasi_metadata(db):
    ins, fact, resep = _lengkapi_bahan(db, verified_calories=True)
    db.commit()
    from app.routers.recipes import get_recipe

    out = get_recipe(recipe_id=resep.id, db=db)
    assert out.nutrition_quality['kalori']['status'] == 'verified'
    assert out.allergen_quality['status'] == 'belum_diketahui'
    assert out.source_meta['source_recipe'] == 'resep uji'
    assert out.availability_meta['lokal']['terpisah_dari_kualitas_gizi']


def test_master_upsert_mempertahankan_metadata_yang_tidak_dikirim(db):
    ins, fact, resep = _lengkapi_bahan(db, verified_calories=True)
    db.commit()
    from app.routers.master import nutrition_grid, update_nutrition_grid

    # Payload lama (tanpa field metadata baru) tidak boleh menghapus metadata.
    update_nutrition_grid(
        ingredient_id=ins.id,
        payload=NutritionGridUpdate(price_per_kg=16000),
        db=db, _=None,
    )
    baris = next(r for r in nutrition_grid(db=db, _=None)
                 if r.ingredient_id == ins.id)
    assert baris.condition == 'mentah'
    assert baris.data_status == 'unverified'
    assert baris.nutrition is not None
    assert baris.nutrition.value_status['calories']['status'] == 'verified'


def test_llm_menerima_kualitas_dan_melarang_klaim_tanpa_bukti():
    assert 'status kualitas' in llm.SYSTEM_PROMPT.lower()
    assert 'SAW' in llm.SYSTEM_PROMPT
    meta_estimasi = {
        'kalori': {
            'value': 200, 'status': 'estimated',
            'estimation_method': 'konsumsi pangan', 'source': 'uji',
        },
        'protein': {'value': None, 'status': 'unknown'},
    }
    ctx = llm.MenuContext(
        recipe_name='Menu Uji', calories=200, protein=None,
        estimated_cost=5000, budget=6000, gizi_meta=meta_estimasi,
    )
    prompt = llm._prompt(ctx)
    assert 'Estimasi' in prompt
    assert 'Belum diketahui' in prompt
    assert 'konsumsi pangan' in prompt
    assert 'SAW' in prompt
    assert 'jangan mengubah' in prompt.lower()

    fallback = llm.fallback_explanation(ctx)
    assert 'gizinya seimbang' not in fallback.lower()
    assert 'mudah ditemukan' not in fallback.lower()
    assert 'Estimasi' in fallback
    assert 'bukan klaim hasil pengukuran' in fallback.lower()

    # Tanpa metadata pun fallback tidak mengklaim verifikasi.
    kosong = llm.fallback_explanation(llm.MenuContext(recipe_name='Menu'))
    assert 'bukan klaim hasil pengukuran' in kosong.lower()

    plan_ctx = llm.PlanContext(
        n_waktu_makan=3, daftar_menu=('Sarapan: Menu Uji',),
        energi_pct=90, protein_pct=100, total_biaya=30000, anggaran=50000,
        kualitas_gizi=meta_estimasi,
    )
    plan_prompt = llm._plan_prompt(plan_ctx)
    assert 'Estimasi' in plan_prompt
    assert 'SAW' in plan_prompt
    plan_fb = llm.plan_fallback(plan_ctx)
    assert 'memenuhi kebutuhan gizi' not in plan_fb.lower()
    assert 'mudah ditemukan' not in plan_fb.lower()
    assert 'Estimasi' in plan_fb

    sppg_ctx = llm.PlanContext(
        n_waktu_makan=1, kelompok='SD kelas 1-3', jumlah_siswa=100,
        daftar_menu=('Pokok: Menu Uji',), kualitas_gizi=meta_estimasi,
    )
    sppg_prompt = llm._plan_prompt(sppg_ctx)
    assert 'Estimasi' in sppg_prompt
    sppg_fb = llm.plan_fallback(sppg_ctx)
    assert 'gizi seimbang' not in sppg_fb.lower()
    assert 'Estimasi' in sppg_fb
