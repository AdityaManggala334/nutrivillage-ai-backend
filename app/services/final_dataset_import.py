"""Importer DatasetV2 FINAL (Stage 5B.3.14) — additive, dry-run, idempotent.

Tidak menyentuh baris legacy (dataset_version LEGACY); membuat baris final
baru (dataset_version FINAL_5B311) + tabel metadata/mapping/evidence.
"""
from __future__ import annotations
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any
import csv, hashlib, io, json, uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.catalog import (
    Ingredient, IngredientAllergen, LocalProductionRecord, NutritionFact, Region,
)
from app.models.final_dataset import (
    AllergenFinalEvidence, DatasetImportBatch, FinalIngredientAttributes,
    IngredientIdMap, NutritionAttributeStatus, RecipeIdMap, SeasonalEvidence,
)
from app.models.enums import (
    IngredientCategory, MbgSlot, PriceSourceType, PriceStatus, RecipeCategory,
)
from app.models.price import Price
from app.models.recipe import Recipe, RecipeIngredient

DATASET_DIR = Path('/home/amputra/Downloads/Project Nutrivillage AI/NEW/DatasetV2/NutriVillage_AI_Dataset_FINAL')
VERSION = 'FINAL_5B311'
EXPECTED = {'02_master_bahan_pangan.csv':73,'03_komposisi_gizi.csv':73,'03b_status_nutrisi_per_atribut.csv':1314,'04_resep_bahan.csv':625,'04b_resep_kandidat_perubahan.csv':9,'01_master_hidangan.csv':120,'05_harga_bahan.csv':73,'06_ketersediaan_bahan_lokal.csv':10,'06b_ketersediaan_musiman.csv':74,'07_alergen_bahan.csv':73,'07b_alergen_komponen.csv':79}
REQUIRED_HEADERS = {
 '02_master_bahan_pangan.csv':['id_bahan','id_bahan_lama','nama_bahan','kondisi_bahan','satuan_dasar'],
 '03_komposisi_gizi.csv':['id_bahan','status_padanan','bdd_persen'],
 '03b_status_nutrisi_per_atribut.csv':['id_bahan','nutrien','eligibility_atribut'],
 '04_resep_bahan.csv':['id_resep','id_hidangan','id_bahan','jumlah_bahan','satuan'],
 '01_master_hidangan.csv':['id_hidangan','nama_hidangan','status_kualitas_resep_final','eligibility_hidangan','direct_serving_category'],
 '05_harga_bahan.csv':['id_bahan','harga','satuan_harga','status_verifikasi','wilayah_operasional'],
 '06_ketersediaan_bahan_lokal.csv':['id_observasi','komoditas','nilai','status_pemetaan'],
 '06b_ketersediaan_musiman.csv':['seasonality_id','status_bukti_musiman','eligibility_musiman'],
 '07_alergen_bahan.csv':['id_bahan','alergen','status_alergen','cross_contact_status','not_guaranteed_free'],
 '07b_alergen_komponen.csv':['evidence_id','id_bahan','komponen_alergen','component_status'],
}
KATEGORI_BAHAN = {'serealia':IngredientCategory.POKOK,'umbi':IngredientCategory.POKOK,'daging':IngredientCategory.PROTEIN,'telur':IngredientCategory.PROTEIN,'ikan':IngredientCategory.PROTEIN,'kacang_kacangan':IngredientCategory.PROTEIN,'sayuran':IngredientCategory.SAYUR,'buah':IngredientCategory.BUAH,'bumbu':IngredientCategory.BUMBU,'susu':IngredientCategory.SUSU,'pemanis':IngredientCategory.LAINNYA,'olahan_kelapa':IngredientCategory.LAINNYA,'minyak_lemak':IngredientCategory.LAINNYA,'air':IngredientCategory.LAINNYA}
MBG_SLOT = {'serealia':MbgSlot.POKOK,'umbi':MbgSlot.POKOK,'daging':MbgSlot.HEWANI,'telur':MbgSlot.HEWANI,'ikan':MbgSlot.HEWANI,'kacang_kacangan':MbgSlot.NABATI,'sayuran':MbgSlot.SAYUR,'buah':MbgSlot.BUAH,'susu':MbgSlot.SUSU}
KATEGORI_RESEP = {'lauk_hewani':RecipeCategory.LAUK,'lauk_nabati':RecipeCategory.LAUK,'sayuran':RecipeCategory.SAYUR,'buah':RecipeCategory.CAMILAN,'karbohidrat':RecipeCategory.MAKANAN_UTAMA,'susu':RecipeCategory.MINUMAN}
NUTRIEN_MESIN = {'energi_kkal':'calories','protein_g':'protein','lemak_g':'fat','karbohidrat_g':'carbs','serat_g':'fiber','natrium_mg':'sodium_mg','kalsium_mg':'calcium_mg','besi_mg':'iron_mg','vitamin_c_mg':'vitamin_c_mg'}

def _read(folder: Path, name: str):
    p = folder/name
    if not p.exists(): raise FileNotFoundError(name)
    txt=p.read_text(encoding='utf-8-sig')
    r=csv.DictReader(io.StringIO(txt))
    return list(r.fieldnames or []), list(r)

def _empty(v): return v is None or str(v).strip()=='' or str(v).strip().lower() in ('null','none','nan')
def _num(v):
    if _empty(v): return None
    try: return float(str(v).replace(',',''))
    except Exception: return None
def _date(v):
    s=str(v or '').strip()
    for fmt in ('%Y-%m-%d','%d-%m-%Y','%Y-%m-%dT%H:%M:%S'):
        try: return datetime.strptime(s[:19] if 'T' in s else s[:10], fmt).date()
        except Exception: pass
    raise ValueError(f'tanggal tidak valid: {v!r}')
def _bool(v): return str(v).strip().lower() in ('1','true','ya','yes')
def _status_lower(v): return str(v or '').strip().lower()

def preflight(folder: Path = DATASET_DIR) -> dict:
    status={'ok':True,'errors':[],'warnings':[],'files':{},'checksum':{}}
    for name, expected in EXPECTED.items():
        if not (folder/name).exists():
            status['errors'].append(f'file hilang: {name}'); status['ok']=False; continue
        fields, rows = _read(folder,name)
        missing=[h for h in REQUIRED_HEADERS.get(name,[]) if h not in fields]
        if missing: status['errors'].append(f'{name}: header hilang {missing}'); status['ok']=False
        if len(rows)!=expected: status['errors'].append(f'{name}: baris {len(rows)} != {expected}'); status['ok']=False
        status['files'][name]={'rows':len(rows),'columns':len(fields)}
        status['checksum'][name]=hashlib.sha256((folder/name).read_bytes()).hexdigest()
    for name in ('04b_resep_kandidat_perubahan.csv','arsip/09_nilai_gizi_hidangan_historis_uji_DEPRECATED.csv','arsip/10_estimasi_gizi_hidangan_uji_DEPRECATED.csv','arsip/11_estimasi_biaya_hidangan_uji_DEPRECATED.csv'):
        if (folder/name).exists(): status['warnings'].append(f'diabaikan sebagai data aktif: {name}')
    return status

def run_import(db: Session, folder: Path = DATASET_DIR, *, dry_run: bool = True, batch_uuid: str | None = None) -> dict:
    pf=preflight(folder)
    if not pf['ok']: raise ValueError('preflight gagal: '+'; '.join(pf['errors']))
    batch_uuid=batch_uuid or str(uuid.uuid4())
    counts=Counter(); errors=[]
    if dry_run:
        return {'status':'DRY_RUN_OK','batch_uuid':batch_uuid,'dry_run':True,'preflight':pf,'would_import':{n:EXPECTED[n] for n in EXPECTED},'errors':errors}
    try:
        # ---- master
        _, master=_read(folder,'02_master_bahan_pangan.csv')
        _, attrs=_read(folder,'03b_status_nutrisi_per_atribut.csv')
        _, gizi_rows=_read(folder,'03_komposisi_gizi.csv')
        _, price_rows=_read(folder,'05_harga_bahan.csv')
        _, local_rows=_read(folder,'06_ketersediaan_bahan_lokal.csv')
        _, season_rows=_read(folder,'06b_ketersediaan_musiman.csv')
        _, allergen_rows=_read(folder,'07_alergen_bahan.csv')
        _, ev_rows=_read(folder,'07b_alergen_komponen.csv')
        _, menu_rows=_read(folder,'01_master_hidangan.csv')
        _, resep_rows=_read(folder,'04_resep_bahan.csv')
        region_names={r.name:r for r in db.scalars(select(Region))}
        final_ing={}; legacy_ing={}
        # clear prior final rows only (no legacy)
        old_final_ids=[i.id for i in db.scalars(select(Ingredient).where(Ingredient.dataset_version==VERSION))]
        old_final_recipe_ids=[r.id for r in db.scalars(select(Recipe).where(Recipe.dataset_version==VERSION))]
        if old_final_recipe_ids:
            db.execute(delete(RecipeIngredient).where(RecipeIngredient.recipe_id.in_(old_final_recipe_ids)))
            db.execute(delete(RecipeIdMap).where(RecipeIdMap.final_recipe_id.in_(old_final_recipe_ids)))
            db.execute(delete(Recipe).where(Recipe.id.in_(old_final_recipe_ids)))
        if old_final_ids:
            db.execute(delete(NutritionAttributeStatus).where(NutritionAttributeStatus.ingredient_id.in_(old_final_ids)))
            db.execute(delete(AllergenFinalEvidence).where(AllergenFinalEvidence.ingredient_id.in_(old_final_ids)))
            db.execute(delete(SeasonalEvidence).where(SeasonalEvidence.ingredient_id.in_(old_final_ids)))
            db.execute(delete(IngredientAllergen).where(IngredientAllergen.ingredient_id.in_(old_final_ids)))
            db.execute(delete(NutritionFact).where(NutritionFact.ingredient_id.in_(old_final_ids)))
            db.execute(delete(Price).where(Price.ingredient_id.in_(old_final_ids)))
            db.execute(delete(FinalIngredientAttributes).where(FinalIngredientAttributes.ingredient_id.in_(old_final_ids)))
            db.execute(delete(IngredientIdMap).where(IngredientIdMap.final_ingredient_id.in_(old_final_ids)))
            db.execute(delete(Ingredient).where(Ingredient.id.in_(old_final_ids)))
        # local/season previous final rows
        db.execute(delete(LocalProductionRecord).where(LocalProductionRecord.source_observation_id.like('LOC%')))
        db.execute(delete(SeasonalEvidence))
        db.flush()
        # legacy ingredients lookup
        for i in db.scalars(select(Ingredient).where(Ingredient.dataset_version=='LEGACY')):
            if i.code: legacy_ing[i.code]=i
        for row in master:
            bid=row['id_bahan']; legacy_code=row.get('id_bahan_lama','')
            if legacy_code not in legacy_ing: raise ValueError(f'legacy code {legacy_code} untuk {bid} tidak ada')
            g=Ingredient(code=bid, name=row['nama_bahan'], category=KATEGORI_BAHAN.get(row.get('kelompok_bahan',''),IngredientCategory.LAINNYA), unit=(row.get('satuan_dasar') or 'g'), condition=(row.get('kondisi_bahan') or None), identity_status=(row.get('status_identitas') or None), data_status=(row.get('status_data') or 'unverified'), source_data=(row.get('sumber_data') or None), mbg_slot=MBG_SLOT.get(row.get('kelompok_bahan','')), allergens=[], dataset_version=VERSION, is_active=True)
            db.add(g); db.flush(); final_ing[bid]=g
            counts['ingredients']+=1
            db.add(IngredientIdMap(legacy_code=legacy_code, legacy_ingredient_id=legacy_ing[legacy_code].id, canonical_id=bid, final_ingredient_id=g.id, mapping_method='id_bahan_lama_exact_73_73', evidence_source='02_master_bahan_pangan.csv id_bahan_lama vs ingredients.code', mapping_status='verified_exact'))
            db.add(FinalIngredientAttributes(ingredient_id=g.id, nama_bahan_asli=row.get('nama_bahan_asli') or None, kelompok_bahan=row.get('kelompok_bahan') or None, subkelompok=row.get('subkelompok') or None, nama_latin_kandidat=row.get('nama_latin_kandidat') or None, status_nama_latin_kandidat=row.get('status_nama_latin_kandidat') or None, kondisi_bahan_kandidat=row.get('kondisi_bahan_kandidat') or None, status_kondisi_kandidat=row.get('status_kondisi_kandidat') or None, status_satuan=row.get('status_satuan') or None, canonical_decision=row.get('canonical_decision') or None, status_gizi=row.get('status_gizi') or None, status_alergen=row.get('status_alergen') or None, status_harga=row.get('status_harga') or None, status_lokal=row.get('status_lokal') or None, eligibility_master=row.get('eligibility_master') or None, catatan_kualitas=row.get('catatan_kualitas') or None))
        # ---- nutrition + attributes
        for row in gizi_rows:
            g=final_ing[row['id_bahan']]
            details={k:row.get(k) for k in row if k in ('fosfor_mg','kalium_mg','tembaga_mg','seng_mg','vitamin_b1_mg','vitamin_b2_mg','niasin_mg','vitamin_a_ug','karoten_ug')}
            nf=NutritionFact(ingredient_id=g.id, calories=_num(row.get('energi_kkal')), protein=_num(row.get('protein_g')), carbs=_num(row.get('karbohidrat_g')), fat=_num(row.get('lemak_g')), fiber=_num(row.get('serat_g')), bdd_percent=_num(row.get('bdd_persen')), calcium_mg=_num(row.get('kalsium_mg')), iron_mg=_num(row.get('besi_mg')), vitamin_a_mcg=None, vitamin_c_mg=_num(row.get('vitamin_c_mg')), sugar_g=None, sodium_mg=_num(row.get('natrium_mg')), details=details, source=(row.get('sumber_nilai') or '')[:100], basis=row.get('basis_nilai_gizi') or None, condition=(final_ing[row['id_bahan']].condition or None), data_status=_status_lower(row.get('status_kualitas_komposisi')), estimation_method=(row.get('status_sumber') or None), bdd_status='NOT_AVAILABLE' if _empty(row.get('bdd_persen')) else 'UNVERIFIED', status_kualitas_komposisi=row.get('status_kualitas_komposisi') or None, eligibility_komposisi=row.get('eligibility_komposisi') or None, karantina_5b33=_bool('ya' if row.get('karantina_5b33')=='ya' else 'tidak'), dataset_version=VERSION)
            db.add(nf); counts['nutrition_facts']+=1
        for row in attrs:
            g=final_ing[row['id_bahan']]
            db.add(NutritionAttributeStatus(ingredient_id=g.id, nutrien=row['nutrien'], nilai=_num(row.get('nilai')), sel_kosong=row.get('sel_kosong')=='ya', status_kualitas=row.get('status_kualitas'), status_padanan=row.get('status_padanan'), status_sumber=row.get('status_sumber'), basis_nilai_gizi=row.get('basis_nilai_gizi'), karantina_5b33=row.get('karantina_5b33')=='ya', eligibility_atribut=row['eligibility_atribut'], alasan=row.get('alasan'), dataset_version=VERSION)); counts['nutrition_attribute_status']+=1
        # ---- prices
        for row in price_rows:
            g=final_ing[row['id_bahan']]; w=row.get('wilayah','')
            reg=region_names.get('Kabupaten Madiun') if 'Kabupaten Madiun' in w else (region_names.get('Kota Madiun') if 'Kota Madiun' in w else None)
            st=row.get('status_verifikasi','').strip()
            db.add(Price(ingredient_id=g.id, region_id=(reg.id if reg else None), price=_num(row.get('harga')) or 0.0, unit=row.get('satuan_harga') or 'kg', recorded_date=_date(row.get('tanggal_harga')), source_type=PriceSourceType.MANUAL, source=(row.get('sumber') or '')[:150], source_url=row.get('url_sumber') or None, status=(PriceStatus.APPROVED if st in ('VERIFIED','REVIEWED') else PriceStatus.PENDING), data_status=st.lower(), price_basis=None, basis_harga=row.get('basis_harga') or None, wilayah_administratif=row.get('wilayah') or None, wilayah_operasional=row.get('wilayah_operasional') or None, eligibility_harga=row.get('eligibility_harga') or None, dataset_version=VERSION)); counts['prices']+=1
        # ---- local production / seasonal
        for row in local_rows:
            lid=row['id_observasi']; g=final_ing.get(row.get('id_bahan','')) if row.get('id_bahan') else None
            reg=region_names.get('Kabupaten Madiun')
            db.add(LocalProductionRecord(ingredient_id=(g.id if g else None), commodity_name=row['komoditas'], mapping_status=row.get('status_pemetaan') or 'unmapped', region_id=(reg.id if reg else None), region_name=row.get('wilayah') or 'Kabupaten Madiun', period_year=int(float(row.get('tahun') or 2025)), period_month=None, data_kind='annual_production', value=_num(row.get('nilai')), unit=row.get('satuan') or None, source_institution=row.get('instansi_sumber') or None, source_url=row.get('url_sumber') or None, source_document_id=lid, data_status=_status_lower(row.get('status_kualitas') or row.get('status_data') or 'reviewed'), estimation_method=None, dedupe_key=f'FINAL_{lid}', notes=row.get('catatan_final') or row.get('catatan') or None, wilayah_operasional=row.get('wilayah_operasional') or 'MADIUN_LOCAL', source_observation_id=lid, id_bahan_kandidat=row.get('id_bahan_kandidat') or None, status_kualitas=row.get('status_kualitas') or None, catatan_final=row.get('catatan_final') or None)); counts['local_production_records']+=1
        for row in season_rows:
            g=final_ing.get(row.get('id_bahan','')) if row.get('id_bahan') else None
            db.add(SeasonalEvidence(evidence_id=row['seasonality_id'], ingredient_id=(g.id if g else None), nama_bahan=row.get('nama_bahan') or None, wilayah_operasional=row.get('wilayah_operasional') or 'MADIUN_LOCAL', status_bukti_musiman=row.get('status_bukti_musiman') or None, tingkat_kepastian=row.get('tingkat_kepastian') or None, komoditas_sumber=row.get('komoditas_sumber') or None, periode=row.get('periode') or None, jenis_bukti=row.get('jenis_bukti') or None, sumber_id=row.get('sumber_id') or None, source_url=row.get('url') or None, bukti=row.get('bukti') or None, keterbatasan=row.get('keterbatasan') or None, eligibility_musiman=row.get('eligibility_musiman') or None, catatan_final=row.get('catatan_final') or None)); counts['seasonal_evidence']+=1
        # ---- recipes/menu
        menu_by={r['id_hidangan']:r for r in menu_rows}; final_recipe={}
        for row in menu_rows:
            hid=row['id_hidangan']; code='FNL-'+hid
            cat=KATEGORI_RESEP.get(row.get('kategori',''),RecipeCategory.MAKANAN_UTAMA)
            rec=Recipe(code=code, name=row['nama_hidangan'], category=cat, description=(row.get('deskripsi') or '')[:2000] or None, servings=1, cooking_time_min=30, data_status='unverified', source_recipe=(row.get('sumber_data') or 'DatasetV2 FINAL 5B.3.11')[:200] or None, dataset_version=VERSION, is_active=True, status_kualitas_resep_final=row.get('status_kualitas_resep_final') or None, eligibility_resep=row.get('eligibility_hidangan') or None, basis_porsi_status=row.get('recipe_quantity_status') or None, yield_status=row.get('cooking_yield_status') or None, direct_serving_category=row.get('direct_serving_category') or None, source_recipe_final=row.get('id_hidangan') or hid, catatan_final=row.get('catatan_final') or None)
            db.add(rec); db.flush(); final_recipe[hid]=rec; counts['recipes']+=1
            db.add(RecipeIdMap(final_recipe_id=rec.id, id_hidangan=hid, id_resep=row.get('id_resep') or ('R_'+hid), legacy_recipe_code=None, legacy_recipe_id=None, mapping_status='new_final_dataset', evidence='resep final 5B.3.11; tidak ada mapping 1:1 legacy (2/57 exact name tidak cukup)'))
        for row in resep_rows:
            hid=row['id_hidangan']; rec=final_recipe[hid]; g=final_ing[row['id_bahan']]
            db.add(RecipeIngredient(recipe_id=rec.id, ingredient_id=g.id, name=g.name, quantity=_num(row.get('jumlah_bahan')) or 0.0, unit=row.get('satuan') or 'g', estimated_price=0.0, is_pantry=False, note=(row.get('catatan') or '')[:100] or None, weight_gross_g=_num(row.get('berat_kotor_g')), weight_net_g=_num(row.get('berat_bersih_g')), original_unit=row.get('satuan') or None, cooking_method=((row.get('metode_pengolahan') or '')[:100] or None), data_status=(row.get('status_kualitas_resep_final') or None), sumber_metode=row.get('sumber_metode') or None, status_nutrisi_bahan=None, dataset_version=VERSION)); counts['recipe_ingredients']+=1
        # ---- allergens
        allergen_main={r['id_bahan']:r for r in allergen_rows}
        for row in ev_rows:
            g=final_ing[row['id_bahan']]; main=allergen_main.get(row['id_bahan'],{})
            status=row.get('component_status') or row.get('status') or 'UNKNOWN'
            db.add(AllergenFinalEvidence(ingredient_id=g.id, component_name=row.get('komponen_alergen') or row.get('alergen') or 'UNKNOWN', component_status=status, quality_status=row.get('status_kualitas') or main.get('status_verifikasi'), status_verifikasi=main.get('status_verifikasi'), cross_contact_status=main.get('cross_contact_status') or 'UNKNOWN', not_guaranteed_free=main.get('not_guaranteed_free') or 'ya', source=(row.get('source_ids') or main.get('sumber') or '')[:255] or None, catatan=row.get('keterbatasan') or main.get('catatan') or None, possible_allergens=main.get('possible_allergens') or None, dataset_version=VERSION)); counts['allergen_final_evidence']+=1
            if status in ('CONTAINS','UNKNOWN_PRODUCT_DEPENDENT'):
                token=(row.get('komponen_alergen') or row.get('alergen') or '').strip()[:40]
                if token:
                    g.allergens=list(dict.fromkeys(list(g.allergens or [])+[token]))
                    db.add(IngredientAllergen(ingredient_id=g.id, token=token, status=('terverifikasi' if main.get('status_verifikasi')=='VERIFIED' else 'kandidat'), cross_contamination_risk='belum_diketahui', source='FINAL_5B311', data_status='unverified'))
        # ensure every final ingredient has at least one evidence row (NO_KNOWN/UNKNOWN explicit)
        ev_ids = {row['id_bahan'] for row in ev_rows}
        for bid,g in final_ing.items():
            main=allergen_main.get(bid,{})
            if bid not in ev_ids:
                st=main.get('status_alergen') or 'UNKNOWN'
                comp='NO_KNOWN_ALLERGEN' if st=='NO_KNOWN_ALLERGEN' else 'UNKNOWN'
                db.add(AllergenFinalEvidence(ingredient_id=g.id, component_name=comp, component_status=comp, quality_status=main.get('status_verifikasi'), status_verifikasi=main.get('status_verifikasi'), cross_contact_status=main.get('cross_contact_status') or 'UNKNOWN', not_guaranteed_free=main.get('not_guaranteed_free') or 'ya', source=(main.get('sumber') or '')[:255] or None, catatan=main.get('catatan') or None, possible_allergens=main.get('possible_allergens') or None, dataset_version=VERSION)); counts['allergen_final_evidence']+=1
        # batch log
        batch=DatasetImportBatch(batch_uuid=batch_uuid, dataset_version=VERSION, mode='apply', status='APPLIED', checksum_manifest=hashlib.sha256(json.dumps(pf['checksum'],sort_keys=True).encode()).hexdigest(), row_counts=dict(counts), error_count=len(errors), finished_at=datetime.utcnow())
        db.add(batch); db.commit()
        return {'status':'APPLIED','batch_uuid':batch_uuid,'dry_run':False,'row_counts':dict(counts),'errors':errors,'preflight':pf}
    except Exception:
        db.rollback(); raise
