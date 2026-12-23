"""Kontrak respons Stage 4A: field alokasi sesi, status, dan ringkasan harian.

Tes ini hanya memvalidasi schema Pydantic dan konsistensi payload. Tidak ada
perhitungan rekomendasi atau agregasi bisnis yang dijalankan oleh schema.
"""
from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from app.schemas import recommendation as schema

FACTOR = 0.917
DAILY_ENERGY = 2430.0
DAILY_PROTEIN = 65.0
DAILY_BUDGET = 50_000


def _item(
    *,
    recipe_id: int = 1,
    nama: str = "Contoh Paket",
    biaya: float = 10658,
    kalori: float = 676,
    protein: float = 24.0,
    gula: float = 8.1,
    natrium: float = 420,
    slot: str = "pokok",
    menutup: list[str] | None = None,
) -> dict:
    data = {
        "slot": slot,
        "recipe_id": recipe_id,
        "nama_menu": nama,
        "biaya": biaya,
        "kalori": kalori,
        "protein": protein,
        "kalsium_mg": 200,
        "besi_mg": 3.2,
        "vitamin_a_mcg": 300,
        "vitamin_c_mg": 18,
        "gula_g": gula,
        "natrium_mg": natrium,
        "score_nutrition": 0.7,
        "score_budget": 0.8,
        "score_seasonal": 0.6,
        "score_local": 0.7,
        "score_total": 0.7,
    }
    if menutup is not None:
        data["menutup"] = menutup
    return data


def _ringkas(
    *,
    total_biaya: float = 10658,
    total_kcal: float = 676,
    total_protein: float = 24.0,
    sisa_anggaran: float = 2973,
    pemakaian_anggaran: float = 78.2,
    pct_kcal: float = 102.0,
    pct_protein: float = 135.4,
    gula_g: float = 8.1,
    natrium_mg: float = 420,
    gula_pct_energi: float = 4.8,
    patuh_anggaran: bool = True,
) -> dict:
    return {
        "jumlah_komponen": 1,
        "total_biaya": total_biaya,
        "sisa_anggaran": sisa_anggaran,
        "pemakaian_anggaran": pemakaian_anggaran,
        "total_kcal": total_kcal,
        "total_protein": total_protein,
        "pct_kcal": pct_kcal,
        "pct_protein": pct_protein,
        "gula_g": gula_g,
        "natrium_mg": natrium_mg,
        "gula_pct_energi": gula_pct_energi,
        "patuh_anggaran": patuh_anggaran,
        "patuh_ggl": True,
    }


def _sesi(
    *,
    waktu: str = "Sarapan",
    slot: str = "sarapan",
    jenis_sesi: str | None = None,
    anggaran_per_porsi: float = 13631.41,
    ringkas: dict | None = None,
    paket: list[dict] | None = None,
    **alokasi,
) -> dict:
    data = {
        "waktu": waktu,
        "slot": slot,
        "anggaran_per_porsi": anggaran_per_porsi,
        "paket": paket if paket is not None else [_item()],
        "ringkas": ringkas if ringkas is not None else _ringkas(),
    }
    if jenis_sesi is not None:
        data["jenis_sesi"] = jenis_sesi
    data.update(alokasi)
    return data


def _sesi_sarapan() -> dict:
    return _sesi(
        waktu="Sarapan",
        slot="sarapan",
        jenis_sesi="utama",
        anggaran_per_porsi=13631.41,
        ringkas=_ringkas(),
        paket=[_item()],
        share_energi=0.25,
        share_anggaran=0.25,
        target_energi_kcal=607.5,
        aktual_energi_kcal=619.89,
        shortfall_energi_kcal=0.0,
        budget_target_slot=12500,
        actual_cost_slot=9773,
        remaining_budget_slot=2727,
        status_kandidat_slot="terpilih",
        status_anggaran_slot="dalam_anggaran",
        status_energi_slot="terpenuhi",
    )


def _sesi_siang() -> dict:
    return _sesi(
        waktu="Makan Siang",
        slot="makan_siang",
        jenis_sesi="utama",
        anggaran_per_porsi=23854.96,
        ringkas=_ringkas(
            total_biaya=25000,
            total_kcal=950,
            total_protein=30.5,
            sisa_anggaran=-1145,
            pemakaian_anggaran=104.8,
            pct_kcal=81.9,
            pct_protein=98.4,
            gula_g=12.0,
            natrium_mg=780,
            gula_pct_energi=5.1,
            patuh_anggaran=False,
        ),
        paket=[_item(
            recipe_id=2, nama="Contoh Paket Siang", biaya=25000,
            kalori=950, protein=30.5, gula=12.0, natrium=780,
        )],
        share_energi=0.4375,
        share_anggaran=0.4375,
        target_energi_kcal=1063.125,
        aktual_energi_kcal=871.15,
        shortfall_energi_kcal=191.975,
        budget_target_slot=21875,
        actual_cost_slot=22925,
        remaining_budget_slot=-1050,
        status_kandidat_slot="terpilih",
        status_anggaran_slot="melebihi_anggaran",
        status_energi_slot="tidak_terpenuhi",
    )


def _sesi_malam() -> dict:
    return _sesi(
        waktu="Makan Malam",
        slot="makan_malam",
        jenis_sesi="utama",
        anggaran_per_porsi=17039.26,
        ringkas=_ringkas(
            total_biaya=13100,
            total_kcal=872,
            total_protein=19.0,
            sisa_anggaran=3939,
            pemakaian_anggaran=76.9,
            pct_kcal=105.3,
            pct_protein=85.8,
            gula_g=6.5,
            natrium_mg=510,
            gula_pct_energi=3.0,
        ),
        paket=[_item(
            recipe_id=3, nama="Contoh Paket Malam", biaya=13100,
            kalori=872, protein=19.0, gula=6.5, natrium=510,
        )],
        share_energi=0.3125,
        share_anggaran=0.3125,
        target_energi_kcal=759.375,
        aktual_energi_kcal=799.62,
        shortfall_energi_kcal=0.0,
        budget_target_slot=15625,
        actual_cost_slot=12013,
        remaining_budget_slot=3612,
        status_kandidat_slot="terpilih",
        status_anggaran_slot="dalam_anggaran",
        status_energi_slot="terpenuhi",
    )


def _payload_lama() -> dict:
    return {
        "keluarga": {
            "status": "ok",
            "slot_wajib": ["pokok", "hewani", "nabati", "sayur", "buah", "susu"],
            "target": {"energi_harian": 2430, "protein_harian": 65.0},
            "anggaran_per_porsi": 18175,
            "waktu_makan": [
                {
                    "waktu": "Sarapan",
                    "slot": "sarapan",
                    "anggaran_per_porsi": 13631.41,
                    "paket": [_item()],
                    "ringkas": _ringkas(),
                }
            ],
            "selingan": [],
            "total_biaya_harian": 9773,
            "anggaran_harian": 50000,
            "patuh_anggaran": True,
            "peringatan": [],
            "penyesuaian": [],
            "variasi": 1.0,
            "alasan": None,
            "saran": None,
            "minimum_dibutuhkan": None,
            "slot_ditinggalkan": [],
        },
        "sppg": None,
        "belanja": None,
        "sumber_data": {},
    }


def _payload_baru_satu_hari() -> dict:
    return {
        "keluarga": {
            "status": "ok",
            "slot_wajib": ["pokok", "hewani", "nabati", "sayur", "buah", "susu"],
            "target": {"energi_harian": DAILY_ENERGY, "protein_harian": DAILY_PROTEIN},
            "anggaran_per_porsi": 18175,
            "waktu_makan": [_sesi_sarapan(), _sesi_siang(), _sesi_malam()],
            "selingan": [],
            "ringkasan_nutrisi_harian": {
                "aktual_energi_kcal": 2290.66,
                "aktual_protein_g": 67.4,
                "aktual_karbohidrat_g": None,
                "aktual_lemak_g": None,
                "aktual_serat_g": None,
                "target_energi_harian_kcal": 2430.0,
                "target_protein_harian_g": 65.0,
                "persen_energi": 94.27,
                "persen_protein": 103.69,
                "status_energi": "lengkap",
                "status_protein": "lengkap",
                "status_karbohidrat": "tidak_tersedia",
                "status_lemak": "tidak_tersedia",
                "status_serat": "tidak_tersedia",
            },
            "total_biaya_harian": 44711,
            "anggaran_harian": DAILY_BUDGET,
            "patuh_anggaran": True,
            "peringatan": [],
            "penyesuaian": [],
            "variasi": 1.0,
            "alasan": None,
            "saran": None,
            "minimum_dibutuhkan": None,
            "slot_ditinggalkan": [],
        },
        "sppg": None,
        "belanja": None,
        "sumber_data": {},
    }


def _sesi_kosong() -> dict:
    return {
        "waktu": "Selingan",
        "slot": "selingan_sore",
        "jenis_sesi": "selingan",
        "anggaran_per_porsi": 5452.56,
        "share_energi": 0.10,
        "share_anggaran": 0.10,
        "target_energi_kcal": 243.0,
        "budget_target_slot": 5000,
        "status_kandidat_slot": "tidak_ada_kandidat",
        "status_anggaran_slot": "tidak_dievaluasi",
        "status_energi_slot": "tidak_dievaluasi",
        "paket": [],
        "ringkas": None,
    }


def test_respons_lama_tetap_valid():
    hasil = schema.RekomendasiRespons.model_validate(_payload_lama())
    assert hasil.keluarga is not None
    assert hasil.keluarga.status == "ok"
    assert hasil.keluarga.selingan == []
    assert hasil.keluarga.waktu_makan[0].ringkas is not None


def test_respons_baru_satu_hari_valid():
    hasil = schema.RekomendasiRespons.model_validate(_payload_baru_satu_hari())
    keluarga = hasil.keluarga
    assert keluarga is not None
    assert len(keluarga.waktu_makan) == 3
    assert keluarga.waktu_makan[1].status_anggaran_slot == "melebihi_anggaran"
    assert keluarga.ringkasan_nutrisi_harian is not None
    assert keluarga.ringkasan_nutrisi_harian.aktual_karbohidrat_g is None


def test_field_baru_tidak_terpotong():
    hasil = schema.RekomendasiRespons.model_validate(_payload_baru_satu_hari())
    dump = hasil.model_dump()
    sesi = dump["keluarga"]["waktu_makan"][0]
    for field in (
        "share_energi", "share_anggaran", "target_energi_kcal",
        "aktual_energi_kcal", "shortfall_energi_kcal",
        "budget_target_slot", "actual_cost_slot", "remaining_budget_slot",
        "status_kandidat_slot", "status_anggaran_slot", "status_energi_slot",
        "jenis_sesi",
    ):
        assert field in sesi and sesi[field] is not None, field
    assert dump["keluarga"]["ringkasan_nutrisi_harian"] is not None


def test_field_opsional_default_none():
    sesi = schema.WaktuMakan(
        waktu="Sarapan",
        slot="sarapan",
        anggaran_per_porsi=1000,
        paket=[],
        ringkas=None,
    )
    for field in (
        "share_energi", "share_anggaran", "target_energi_kcal",
        "aktual_energi_kcal", "shortfall_energi_kcal",
        "budget_target_slot", "actual_cost_slot", "remaining_budget_slot",
        "status_kandidat_slot", "status_anggaran_slot", "status_energi_slot",
        "jenis_sesi",
    ):
        assert getattr(sesi, field) is None, field
    assert schema.SelinganItem().slot is None


def test_konsistensi_energi_dengan_ringkas():
    sesi = _sesi(
        ringkas=_ringkas(total_kcal=560, pct_kcal=84.5),
        paket=[_item(kalori=560)],
        anggaran_per_porsi=13631.41,
        target_energi_kcal=607.5,
        aktual_energi_kcal=513.52,
        shortfall_energi_kcal=93.98,
        budget_target_slot=12500,
        actual_cost_slot=9773,
        remaining_budget_slot=2727,
        status_kandidat_slot="terpilih",
        status_anggaran_slot="dalam_anggaran",
        status_energi_slot="tidak_terpenuhi",
    )
    model = schema.WaktuMakan.model_validate(sesi)
    assert round(560 * FACTOR, 2) == 513.52
    assert model.aktual_energi_kcal == 513.52
    assert model.shortfall_energi_kcal == 93.98


def test_konsistensi_biaya_dan_sisa():
    sesi = _sesi_sarapan()
    model = schema.WaktuMakan.model_validate(sesi)
    assert round(10658 * FACTOR) == 9773
    assert model.actual_cost_slot == 9773
    assert model.remaining_budget_slot == model.budget_target_slot - model.actual_cost_slot
    assert model.remaining_budget_slot == 2727


def test_agregasi_satu_hari():
    hasil = schema.RekomendasiRespons.model_validate(_payload_baru_satu_hari())
    keluarga = hasil.keluarga
    assert keluarga is not None
    total_energi = sum(s.aktual_energi_kcal for s in keluarga.waktu_makan)
    total_biaya = sum(s.actual_cost_slot for s in keluarga.waktu_makan)
    total_sisa = sum(s.remaining_budget_slot for s in keluarga.waktu_makan)
    assert total_energi == pytest.approx(2290.66)
    assert keluarga.ringkasan_nutrisi_harian.aktual_energi_kcal == pytest.approx(total_energi)
    assert total_biaya == 44711 == keluarga.total_biaya_harian
    assert total_sisa == DAILY_BUDGET - total_biaya
    assert keluarga.ringkasan_nutrisi_harian.aktual_protein_g == 67.4


def test_energi_terpenuhi_anggaran_melebihi():
    sesi = _sesi(
        target_energi_kcal=500,
        aktual_energi_kcal=520,
        shortfall_energi_kcal=0,
        budget_target_slot=12500,
        actual_cost_slot=13000,
        remaining_budget_slot=-500,
        status_kandidat_slot="terpilih",
        status_anggaran_slot="melebihi_anggaran",
        status_energi_slot="terpenuhi",
    )
    model = schema.WaktuMakan.model_validate(sesi)
    assert model.status_energi_slot == "terpenuhi"
    assert model.status_anggaran_slot == "melebihi_anggaran"
    assert not hasattr(model, "status_slot")


def test_energi_tidak_terpenuhi_dalam_anggaran():
    sesi = _sesi(
        target_energi_kcal=700,
        aktual_energi_kcal=600,
        shortfall_energi_kcal=100,
        budget_target_slot=12500,
        actual_cost_slot=10000,
        remaining_budget_slot=2500,
        status_kandidat_slot="terpilih",
        status_anggaran_slot="dalam_anggaran",
        status_energi_slot="tidak_terpenuhi",
    )
    model = schema.WaktuMakan.model_validate(sesi)
    assert model.status_energi_slot == "tidak_terpenuhi"
    assert model.status_anggaran_slot == "dalam_anggaran"


def test_sesi_kosong_tidak_pernah_terpenuhi():
    model = schema.WaktuMakan.model_validate(_sesi_kosong())
    assert model.paket == []
    assert model.status_energi_slot == "tidak_dievaluasi"
    assert model.ringkas is None

    bad = copy.deepcopy(_sesi_kosong())
    bad.update({
        "status_kandidat_slot": None,
        "status_anggaran_slot": None,
        "status_energi_slot": "terpenuhi",
        "aktual_energi_kcal": 243.0,
        "shortfall_energi_kcal": 0.0,
    })
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(bad)

    bad_terpilih = copy.deepcopy(_sesi_kosong())
    bad_terpilih["status_kandidat_slot"] = "terpilih"
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(bad_terpilih)


def test_tidak_ada_kandidat_vs_tidak_terjangkau():
    a = schema.WaktuMakan.model_validate(_sesi_kosong())
    calon = copy.deepcopy(_sesi_kosong())
    calon["status_kandidat_slot"] = "tidak_ada_kandidat_terjangkau"
    b = schema.WaktuMakan.model_validate(calon)
    assert a.status_kandidat_slot == "tidak_ada_kandidat"
    assert b.status_kandidat_slot == "tidak_ada_kandidat_terjangkau"

    salah = copy.deepcopy(calon)
    salah["status_anggaran_slot"] = "dalam_anggaran"
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(salah)


def test_data_nutrisi_tidak_lengkap():
    sesi = _sesi_sarapan()
    sesi.update({
        "aktual_energi_kcal": None,
        "shortfall_energi_kcal": None,
        "status_energi_slot": "data_tidak_lengkap",
    })
    model = schema.WaktuMakan.model_validate(sesi)
    assert model.aktual_energi_kcal is None
    assert model.shortfall_energi_kcal is None

    harian = schema.RingkasanNutrisiHarian(
        aktual_energi_kcal=None,
        target_energi_harian_kcal=DAILY_ENERGY,
        status_energi="sebagian",
    )
    assert harian.aktual_energi_kcal is None
    assert harian.aktual_karbohidrat_g is None

    with pytest.raises(ValidationError):
        schema.RingkasanNutrisiHarian(
            aktual_energi_kcal=0,
            target_energi_harian_kcal=DAILY_ENERGY,
            status_energi="sebagian",
        )
    sesi_buruk = _sesi_sarapan()
    sesi_buruk.update({
        "aktual_energi_kcal": 0.0,
        "shortfall_energi_kcal": 0.0,
        "status_energi_slot": "data_tidak_lengkap",
    })
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(sesi_buruk)


def test_payload_selingan_lama_aktual():
    payload = _payload_lama()
    payload["keluarga"]["waktu_makan"] = [{
        "waktu": "Selingan",
        "slot": "selingan_pagi",
        "anggaran_per_porsi": 5452.56,
        "paket": [_item(
            recipe_id=42,
            nama="Pisang",
            biaya=2500,
            kalori=105,
            protein=1.3,
            gula=12.0,
            natrium=1,
            slot="selingan",
            menutup=["buah"],
        )],
        "ringkas": _ringkas(
            total_biaya=2500,
            total_kcal=105,
            total_protein=1.3,
            sisa_anggaran=2952.56,
            pemakaian_anggaran=45.8,
            pct_kcal=42.0,
            pct_protein=6.5,
            gula_g=12.0,
            natrium_mg=1,
            gula_pct_energi=45.7,
        ),
    }]
    hasil = schema.RekomendasiRespons.model_validate(payload)
    assert hasil.keluarga.selingan == []
    assert hasil.keluarga.waktu_makan[0].slot == "selingan_pagi"
    assert hasil.keluarga.waktu_makan[0].paket[0].slot == "selingan"
    assert hasil.keluarga.waktu_makan[0].paket[0].menutup == ["buah"]


def test_validasi_slot_dan_jenis_sesi():
    schema.WaktuMakan.model_validate(_sesi(jenis_sesi="utama", slot="sarapan"))
    schema.WaktuMakan.model_validate(_sesi(
        waktu="Selingan", slot="selingan_pagi", jenis_sesi="selingan",
        anggaran_per_porsi=5000,
    ))
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(_sesi(jenis_sesi="utama", slot="selingan_pagi"))
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(_sesi(
            waktu="Selingan", slot="sarapan", jenis_sesi="selingan",
            anggaran_per_porsi=5000,
        ))
    with pytest.raises(ValidationError):
        schema.SelinganItem(slot="makan_siang")
    with pytest.raises(ValidationError):
        schema.SelinganItem(jenis_sesi="utama")


def test_tidak_ada_target_protein_basis_atau_tp_s():
    for model in (schema.FieldAlokasiSesi, schema.WaktuMakan, schema.SelinganItem):
        assert "target_protein_basis" not in model.model_fields
        assert "target_protein" not in model.model_fields
        assert "tp_s" not in model.model_fields
        assert "cap_per_porsi_slot" not in model.model_fields
    assert "target_protein_harian_g" in schema.RingkasanNutrisiHarian.model_fields


def test_basis_keluarga_dan_per_ekuivalen():
    model = schema.WaktuMakan.model_validate(_sesi_sarapan())
    assert model.ringkas is not None
    assert model.ringkas.total_kcal == 676
    assert round(model.ringkas.total_kcal * FACTOR, 2) == model.aktual_energi_kcal
    assert round(model.ringkas.total_biaya * FACTOR) == model.actual_cost_slot
    assert model.ringkas.sisa_anggaran == 2973
    assert model.remaining_budget_slot == 2727
    assert model.budget_target_slot == 12500
    assert model.anggaran_per_porsi == pytest.approx(12500 / FACTOR, abs=0.01)
    assert model.budget_target_slot != model.anggaran_per_porsi


def test_rupiah_integer_dan_sisa_negatif():
    model = schema.WaktuMakan.model_validate(_sesi_siang())
    assert type(model.budget_target_slot) is int
    assert type(model.actual_cost_slot) is int
    assert type(model.remaining_budget_slot) is int
    assert model.remaining_budget_slot == -1050

    for field, nilai in (
        ("budget_target_slot", 12500.5),
        ("actual_cost_slot", 9773.0),
        ("remaining_budget_slot", -1050.5),
        ("budget_target_slot", "12500"),
    ):
        sesi = _sesi_sarapan()
        sesi[field] = nilai
        with pytest.raises(ValidationError, match="."):
            schema.WaktuMakan.model_validate(sesi)


def test_share_rentang_0_sampai_1():
    for share_energi, share_anggaran in ((0, 0), (1, 1), (0, 1)):
        model = schema.WaktuMakan.model_validate(_sesi(
            share_energi=share_energi,
            share_anggaran=share_anggaran,
        ))
        assert model.share_energi == share_energi
        assert model.share_anggaran == share_anggaran
    for nilai in (-0.01, 1.01):
        with pytest.raises(ValidationError):
            schema.WaktuMakan.model_validate(_sesi(share_energi=nilai))
        with pytest.raises(ValidationError):
            schema.WaktuMakan.model_validate(_sesi(share_anggaran=nilai))


def test_persentase_hanya_saat_lengkap():
    valid = schema.RingkasanNutrisiHarian(
        aktual_energi_kcal=2290.66,
        target_energi_harian_kcal=DAILY_ENERGY,
        persen_energi=94.27,
        status_energi="lengkap",
        aktual_protein_g=67.4,
        target_protein_harian_g=DAILY_PROTEIN,
        persen_protein=103.69,
        status_protein="lengkap",
    )
    assert valid.persen_energi == 94.27
    assert valid.aktual_karbohidrat_g is None

    with pytest.raises(ValidationError):
        schema.RingkasanNutrisiHarian(
            aktual_energi_kcal=None,
            target_energi_harian_kcal=DAILY_ENERGY,
            persen_energi=94.27,
            status_energi="sebagian",
        )
    with pytest.raises(ValidationError):
        schema.RingkasanNutrisiHarian(
            aktual_energi_kcal=None,
            status_energi="lengkap",
        )
    with pytest.raises(ValidationError):
        schema.RingkasanNutrisiHarian(
            aktual_protein_g=65,
            target_protein_harian_g=None,
            persen_protein=100,
            status_protein="lengkap",
        )
    with pytest.raises(ValidationError):
        schema.RingkasanNutrisiHarian(
            aktual_protein_g=None,
            target_protein_harian_g=DAILY_PROTEIN,
            persen_protein=100,
            status_protein="tidak_tersedia",
        )


def test_validasi_silang_shortfall_dan_status():
    salah_shortfall = _sesi_siang()
    salah_shortfall["shortfall_energi_kcal"] = 100.0
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(salah_shortfall)

    salah_terpenuhi = _sesi_siang()
    salah_terpenuhi.update({
        "status_energi_slot": "terpenuhi",
        "aktual_energi_kcal": 800.0,
        "shortfall_energi_kcal": 0.0,
    })
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(salah_terpenuhi)

    salah_tidak_terpenuhi = _sesi_sarapan()
    salah_tidak_terpenuhi.update({
        "status_energi_slot": "tidak_terpenuhi",
        "aktual_energi_kcal": 700.0,
        "shortfall_energi_kcal": 0.0,
    })
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(salah_tidak_terpenuhi)

    salah_belum_lengkap = _sesi_sarapan()
    salah_belum_lengkap.update({
        "status_energi_slot": "data_tidak_lengkap",
        "aktual_energi_kcal": 0.0,
        "shortfall_energi_kcal": 0.0,
    })
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(salah_belum_lengkap)

    salah_anggaran = _sesi_sarapan()
    salah_anggaran["status_anggaran_slot"] = "melebihi_anggaran"
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(salah_anggaran)

    salah_sisa = _sesi_sarapan()
    salah_sisa["remaining_budget_slot"] = 2728
    with pytest.raises(ValidationError):
        schema.WaktuMakan.model_validate(salah_sisa)
