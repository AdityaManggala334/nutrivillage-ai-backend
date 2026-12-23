"""Skema Pydantic untuk mesin rekomendasi (FR-07 s.d. FR-11).

Kontrak input didefinisikan di sini supaya validasi tinggi badan, frekuensi
makan, alergi, dan batas nilai berlaku sama di web, mobile, dan notebook.
Alergen diverifikasi terhadap daftar yang benar-benar ada di tabel
`ingredients.allergens` — nilai tak dikenal ditolak, bukan diabaikan diam-diam
(kalau diabaikan, filter alergi tampak jalan padahal tidak menyaring apa pun).
"""

from __future__ import annotations

import math
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Gender = Literal['laki-laki', 'perempuan']
Aktivitas = Literal['rendah', 'sedang', 'tinggi']
LevelSiswa = Literal['sd_1_3', 'sd_4_6', 'smp', 'sma', 'lainnya']
#: Nama slot waktu makan yang dikenali mesin (urut waktu).
MealSlot = Literal['sarapan', 'selingan_pagi', 'makan_siang', 'selingan_sore', 'makan_malam']
#: Tujuan gizi Explore (FR-03): mengubah bobot SAW / batas lemak.
Goal = Literal['hemat', 'seimbang', 'tinggi-protein', 'rendah-lemak', 'pangan-lokal']
SLOT_SEMUA: tuple[str, ...] = ('sarapan', 'selingan_pagi', 'makan_siang', 'selingan_sore', 'makan_malam')


class StatusKandidatSlot(str, Enum):
    terpilih = 'terpilih'
    tidak_ada_kandidat = 'tidak_ada_kandidat'
    tidak_ada_kandidat_terjangkau = 'tidak_ada_kandidat_terjangkau'


class StatusAnggaranSlot(str, Enum):
    dalam_anggaran = 'dalam_anggaran'
    melebihi_anggaran = 'melebihi_anggaran'
    tidak_dievaluasi = 'tidak_dievaluasi'


class StatusEnergiSlot(str, Enum):
    terpenuhi = 'terpenuhi'
    tidak_terpenuhi = 'tidak_terpenuhi'
    data_tidak_lengkap = 'data_tidak_lengkap'
    tidak_dievaluasi = 'tidak_dievaluasi'


class StatusDataNutrisi(str, Enum):
    lengkap = 'lengkap'
    sebagian = 'sebagian'
    tidak_tersedia = 'tidak_tersedia'


#: Rupiah pada kontrak respons selalu integer, tidak menerima float/string.
StrictRupiahNonNeg = Annotated[int, Field(strict=True, ge=0)]
StrictRupiah = Annotated[int, Field(strict=True)]

#: Alergen yang dikenali mesin. `santan` diturunkan ke `kelapa` oleh mesin.
#: `gandum` (wheat) dan `gluten` sengaja terpisah: alergi gandum dan celiac
#: bukan hal yang sama, dan bahan dapat mengandung salah satu saja.
ALERGEN_DIKENAL = {
    'ikan', 'seafood', 'kacang', 'kedelai', 'gluten', 'gandum', 'telur',
    'kelapa', 'susu', 'santan',
}


class AnggotaIn(BaseModel):
    """Satu anggota keluarga; tinggi badan wajib untuk BMI & energi aktual."""

    name: str = Field(min_length=2, max_length=100)
    age: int = Field(ge=1, le=120)
    gender: Gender
    weight_kg: float = Field(gt=0, le=250)
    height_cm: float = Field(ge=50, le=250)
    activity_level: Aktivitas = 'sedang'
    allergies: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def _cek_alergen(self) -> 'AnggotaIn':
        tak_dikenal = {str(a).strip().lower() for a in self.allergies} - ALERGEN_DIKENAL
        if tak_dikenal:
            raise ValueError(
                'Alergen tidak dikenal: ' + ', '.join(sorted(tak_dikenal))
                + f'. Pilihan yang tersedia: {", ".join(sorted(ALERGEN_DIKENAL))}.'
            )
        return self


class ProfilKeluargaIn(BaseModel):
    daily_budget: float = Field(gt=0, le=50_000_000)
    region: str = Field(min_length=3, max_length=100)
    meals_per_day: int = Field(default=3, ge=1, le=5,
                              description='Frekuensi makan per hari (1-5).')
    # FR-05 revisi: pengguna memilih slot waktu makan secara eksplisit.
    # Kosong = pakai meals_per_day slot pertama (kompatibel API lama/mobile).
    meal_slots: list[MealSlot] = Field(default_factory=list)
    include_susu: bool = True
    goal: Goal = 'seimbang'
    preferences: list[str] = Field(default_factory=list)
    avoided_ingredients: list[str] = Field(default_factory=list)
    members: list[AnggotaIn] = Field(min_length=1, max_length=20)

    @field_validator('daily_budget', mode='before')
    @classmethod
    def _cek_daily_budget(cls, nilai) -> float:
        if isinstance(nilai, bool):
            raise ValueError('daily_budget harus bilangan rupiah bulat, bukan boolean.')
        if nilai is None:
            raise ValueError('daily_budget wajib diisi.')
        try:
            angka = float(nilai.strip() if isinstance(nilai, str) else nilai)
        except (TypeError, ValueError):
            raise ValueError('daily_budget harus berupa angka.')
        if not math.isfinite(angka):
            raise ValueError('daily_budget harus hingga (bukan NaN/infinity).')
        if angka <= 0:
            raise ValueError('daily_budget harus lebih besar dari 0.')
        if angka != int(angka):
            raise ValueError('daily_budget harus bilangan rupiah bulat; '
                             'nilai pecahan tidak dibulatkan.')
        return angka

    @model_validator(mode='after')
    def _validasi_slot(self) -> 'ProfilKeluargaIn':
        from app.services.nutrition_core import default_meal_slots, hitung_sesi

        if self.meal_slots:
            if len(self.meal_slots) != len(set(self.meal_slots)):
                raise ValueError('Slot waktu makan tidak boleh duplikat.')
            if len(self.meal_slots) > 5:
                raise ValueError('Slot waktu makan maksimum 5.')
            urut = [x for x in SLOT_SEMUA if x in self.meal_slots]
            self.meal_slots = urut

        # meal_slots adalah sumber kebenaran; meals_per_day hanya kompatibilitas.
        slots = tuple(self.meal_slots) or default_meal_slots(self.meals_per_day)
        info = hitung_sesi(slots)
        if info['main_meals_count'] < 2:
            raise ValueError(
                'Minimal 2 makan utama (sarapan, makan siang, makan malam).')
        if info['main_meals_count'] > 3:
            raise ValueError('Maksimal 3 makan utama.')
        if info['snack_sessions_count'] > 2:
            raise ValueError('Maksimal 2 sesi selingan.')
        if (self.meal_slots and 'meals_per_day' in self.model_fields_set
                and self.meals_per_day != len(self.meal_slots)):
            raise ValueError(
                f"meals_per_day ({self.meals_per_day}) harus sama dengan jumlah "
                f"meal_slots ({len(self.meal_slots)}).")
        self._counts = info
        return self

    @property
    def counts(self) -> dict:
        """main_meals_count / snack_sessions_count / total_meal_sessions."""
        dari_validator = getattr(self, '_counts', None)
        if dari_validator is not None:
            return dict(dari_validator)
        from app.services.nutrition_core import default_meal_slots, hitung_sesi

        slots = tuple(self.meal_slots) or default_meal_slots(self.meals_per_day)
        return hitung_sesi(slots)

    @model_validator(mode='after')
    def _gabungkan_alergen(self) -> 'ProfilKeluargaIn':
        if not any(m.allergies for m in self.members) and self.meals_per_day > 5:
            raise ValueError('Frekuensi makan maksimum 5 kali/hari.')
        return self

    @property
    def alergi(self) -> list[str]:
        return sorted({str(a).strip().lower() for m in self.members for a in m.allergies})


class KelompokSiswaIn(BaseModel):
    level: LevelSiswa
    student_count: int = Field(ge=0, le=100_000)
    budget_per_portion: float | None = Field(default=None, ge=0)


class ProfilSekolahIn(BaseModel):
    """Input petugas SPPG: sekolah binaan + kelompok penerima manfaat."""

    name: str = Field(min_length=3, max_length=150)
    region: str = Field(min_length=3, max_length=100)
    allergies: list[str] = Field(default_factory=list)
    groups: list[KelompokSiswaIn] = Field(min_length=1, max_length=20)

    @model_validator(mode='after')
    def _cek(self) -> 'ProfilSekolahIn':
        tak_dikenal = {str(a).strip().lower() for a in self.allergies} - ALERGEN_DIKENAL
        if tak_dikenal:
            raise ValueError('Alergen tidak dikenal: ' + ', '.join(sorted(tak_dikenal)))
        if sum(g.student_count for g in self.groups) <= 0:
            raise ValueError('Total siswa harus lebih dari 0.')
        return self


# ------------------------------------------------------------------- keluaran
class ItemPaket(BaseModel):
    slot: str
    recipe_id: int
    kode: str = ''
    nama_menu: str
    menutup: list[str] = Field(default_factory=list)
    biaya: float
    kalori: float
    protein: float
    kalsium_mg: float = 0
    besi_mg: float = 0
    vitamin_a_mcg: float = 0
    vitamin_c_mg: float = 0
    gula_g: float = 0
    natrium_mg: float = 0
    alergen: list[str] = Field(default_factory=list)
    score_nutrition: float
    score_budget: float
    score_seasonal: float
    score_local: float
    score_total: float
    # Metadata kualitas/provenansi aditif (Stage 5B.2A.2.5). Kosong = payload lama.
    gizi_meta: dict = Field(default_factory=dict)
    alergen_meta: dict = Field(default_factory=dict)
    ketersediaan_meta: dict = Field(default_factory=dict)
    sumber_meta: dict = Field(default_factory=dict)
    komposisi_meta: list[dict] = Field(default_factory=list)


class RingkasanPaket(BaseModel):
    jumlah_komponen: int
    total_biaya: float
    sisa_anggaran: float
    pemakaian_anggaran: float
    total_kcal: float | None
    total_protein: float | None
    pct_kcal: float | None
    pct_protein: float | None
    gula_g: float
    natrium_mg: float
    gula_pct_energi: float | None
    patuh_anggaran: bool
    patuh_ggl: bool
    gizi_meta: dict = Field(default_factory=dict)
    ketersediaan_meta: dict = Field(default_factory=dict)


class FieldAlokasiSesi(BaseModel):
    share_energi: float | None = Field(default=None, ge=0, le=1)
    share_anggaran: float | None = Field(default=None, ge=0, le=1)

    target_energi_kcal: float | None = Field(default=None, ge=0)
    aktual_energi_kcal: float | None = Field(default=None, ge=0)
    shortfall_energi_kcal: float | None = Field(default=None, ge=0)

    budget_target_slot: StrictRupiahNonNeg | None = None
    actual_cost_slot: StrictRupiahNonNeg | None = None
    remaining_budget_slot: StrictRupiah | None = None

    status_kandidat_slot: StatusKandidatSlot | None = None
    status_anggaran_slot: StatusAnggaranSlot | None = None
    status_energi_slot: StatusEnergiSlot | None = None

    @model_validator(mode='after')
    def _cek_alokasi(self) -> 'FieldAlokasiSesi':
        if self.budget_target_slot is not None and self.actual_cost_slot is not None:
            if self.remaining_budget_slot is None:
                raise ValueError(
                    'remaining_budget_slot wajib diisi bila anggaran dan biaya tersedia.'
                )
            if self.remaining_budget_slot != (
                self.budget_target_slot - self.actual_cost_slot
            ):
                raise ValueError(
                    'remaining_budget_slot harus sama dengan '
                    'budget_target_slot - actual_cost_slot.'
                )

        if self.status_anggaran_slot is not None:
            if self.status_anggaran_slot == StatusAnggaranSlot.tidak_dievaluasi:
                if (self.actual_cost_slot is not None
                        or self.remaining_budget_slot is not None):
                    raise ValueError(
                        'Status anggaran tidak_dievaluasi tidak boleh memiliki '
                        'actual_cost_slot/remaining_budget_slot.'
                    )
            else:
                if (self.budget_target_slot is None
                        or self.actual_cost_slot is None
                        or self.remaining_budget_slot is None):
                    raise ValueError(
                        'Status anggaran yang dievaluasi memerlukan '
                        'budget_target_slot, actual_cost_slot, dan remaining_budget_slot.'
                    )
                if self.status_anggaran_slot == StatusAnggaranSlot.dalam_anggaran:
                    if self.actual_cost_slot > self.budget_target_slot:
                        raise ValueError(
                            'Status dalam_anggaran tidak sesuai dengan actual_cost_slot.'
                        )
                elif self.status_anggaran_slot == StatusAnggaranSlot.melebihi_anggaran:
                    if self.actual_cost_slot <= self.budget_target_slot:
                        raise ValueError(
                            'Status melebihi_anggaran tidak sesuai dengan actual_cost_slot.'
                        )

        if self.status_energi_slot is not None:
            if self.status_energi_slot in (
                StatusEnergiSlot.data_tidak_lengkap,
                StatusEnergiSlot.tidak_dievaluasi,
            ):
                if (self.aktual_energi_kcal is not None
                        or self.shortfall_energi_kcal is not None):
                    raise ValueError(
                        'Status energi tanpa evaluasi tidak boleh memiliki '
                        'aktual/shortfall energi.'
                    )
            else:
                if (self.target_energi_kcal is None
                        or self.aktual_energi_kcal is None
                        or self.shortfall_energi_kcal is None):
                    raise ValueError(
                        'Status energi yang dievaluasi memerlukan target, aktual, '
                        'dan shortfall energi.'
                    )
                if self.status_energi_slot == StatusEnergiSlot.terpenuhi:
                    if self.aktual_energi_kcal < self.target_energi_kcal:
                        raise ValueError(
                            'Status terpenuhi tidak sesuai dengan aktual energi.'
                        )
                    if abs(self.shortfall_energi_kcal) > 0.01:
                        raise ValueError(
                            'Shortfall energi harus 0 bila target terpenuhi.'
                        )
                elif self.status_energi_slot == StatusEnergiSlot.tidak_terpenuhi:
                    if self.aktual_energi_kcal >= self.target_energi_kcal:
                        raise ValueError(
                            'Status tidak_terpenuhi tidak sesuai dengan aktual energi.'
                        )
                    if self.shortfall_energi_kcal <= 0:
                        raise ValueError(
                            'Shortfall energi harus positif bila target tidak terpenuhi.'
                        )
                    if abs(
                        self.shortfall_energi_kcal
                        - (self.target_energi_kcal - self.aktual_energi_kcal)
                    ) > 0.01:
                        raise ValueError(
                            'Shortfall energi harus sama dengan target - aktual.'
                        )

        if (self.target_energi_kcal is not None
                and self.aktual_energi_kcal is not None
                and self.shortfall_energi_kcal is not None
                and self.status_energi_slot not in (
                    StatusEnergiSlot.data_tidak_lengkap,
                    StatusEnergiSlot.tidak_dievaluasi,
                )):
            if abs(
                self.shortfall_energi_kcal
                - max(0.0, self.target_energi_kcal - self.aktual_energi_kcal)
            ) > 0.01:
                raise ValueError(
                    'shortfall_energi_kcal tidak konsisten dengan target dan aktual.'
                )
        return self


class WaktuMakan(FieldAlokasiSesi):
    jenis_sesi: Literal['utama', 'selingan'] | None = None
    waktu: str
    slot: str = ''
    anggaran_per_porsi: float
    paket: list[ItemPaket] = Field(default_factory=list)
    ringkas: RingkasanPaket | None = None

    @model_validator(mode='after')
    def _cek_sesi(self) -> 'WaktuMakan':
        if self.jenis_sesi == 'utama' and self.slot not in (
            'sarapan', 'makan_siang', 'makan_malam',
        ):
            raise ValueError('jenis_sesi utama hanya untuk slot makan utama.')
        if self.jenis_sesi == 'selingan' and self.slot not in (
            'selingan_pagi', 'selingan_sore',
        ):
            raise ValueError('jenis_sesi selingan hanya untuk slot selingan.')

        if self.status_kandidat_slot is None:
            if (self.status_anggaran_slot is not None
                    or self.status_energi_slot is not None):
                raise ValueError(
                    'Status anggaran/energi memerlukan status_kandidat_slot.'
                )
        elif self.status_kandidat_slot == StatusKandidatSlot.terpilih:
            if not self.paket:
                raise ValueError(
                    'Status kandidat terpilih harus memiliki paket.'
                )
            if self.status_anggaran_slot is None or self.status_energi_slot is None:
                raise ValueError(
                    'Status kandidat terpilih memerlukan status anggaran dan energi.'
                )
        else:
            if self.paket:
                raise ValueError(
                    'Status kandidat tanpa pilihan harus memiliki paket kosong.'
                )
            if self.status_anggaran_slot not in (
                None, StatusAnggaranSlot.tidak_dievaluasi,
            ):
                raise ValueError(
                    'Sesi tanpa kandidat harus berstatus anggaran tidak_dievaluasi.'
                )
            if self.status_energi_slot not in (
                None, StatusEnergiSlot.tidak_dievaluasi,
            ):
                raise ValueError(
                    'Sesi tanpa kandidat harus berstatus energi tidak_dievaluasi.'
                )

        if self.status_energi_slot == StatusEnergiSlot.terpenuhi and not self.paket:
            raise ValueError('Sesi kosong tidak boleh berstatus energi terpenuhi.')
        return self


class SelinganItem(FieldAlokasiSesi):
    waktu: str | None = None
    recipe_id: int | None = Field(default=None, ge=1)
    nama_menu: str | None = None
    slot: Literal['selingan_pagi', 'selingan_sore'] | None = None
    biaya: float | None = Field(default=None, ge=0)
    kalori: float | None = Field(default=None, ge=0)
    protein: float | None = Field(default=None, ge=0)
    jenis_sesi: Literal['selingan'] | None = None


class RingkasanNutrisiHarian(BaseModel):
    aktual_energi_kcal: float | None = Field(default=None, ge=0)
    aktual_protein_g: float | None = Field(default=None, ge=0)
    aktual_karbohidrat_g: float | None = Field(default=None, ge=0)
    aktual_lemak_g: float | None = Field(default=None, ge=0)
    aktual_serat_g: float | None = Field(default=None, ge=0)

    target_energi_harian_kcal: float | None = Field(default=None, ge=0)
    target_protein_harian_g: float | None = Field(default=None, ge=0)

    persen_energi: float | None = Field(default=None, ge=0)
    persen_protein: float | None = Field(default=None, ge=0)

    status_energi: StatusDataNutrisi = StatusDataNutrisi.tidak_tersedia
    status_protein: StatusDataNutrisi = StatusDataNutrisi.tidak_tersedia
    status_karbohidrat: StatusDataNutrisi = StatusDataNutrisi.tidak_tersedia
    status_lemak: StatusDataNutrisi = StatusDataNutrisi.tidak_tersedia
    status_serat: StatusDataNutrisi = StatusDataNutrisi.tidak_tersedia
    # Kualitas data per nutrien (terpisah dari status kelengkapan di atas).
    kualitas_gizi: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def _cek_kelengkapan(self) -> 'RingkasanNutrisiHarian':
        pasangan = (
            ('energi', self.status_energi, self.aktual_energi_kcal,
             self.target_energi_harian_kcal, self.persen_energi),
            ('protein', self.status_protein, self.aktual_protein_g,
             self.target_protein_harian_g, self.persen_protein),
            ('karbohidrat', self.status_karbohidrat,
             self.aktual_karbohidrat_g, None, None),
            ('lemak', self.status_lemak, self.aktual_lemak_g, None, None),
            ('serat', self.status_serat, self.aktual_serat_g, None, None),
        )
        for nama, status, aktual, target, persen in pasangan:
            if status == StatusDataNutrisi.lengkap:
                if aktual is None:
                    raise ValueError(
                        f'Status {nama} lengkap memerlukan nilai aktual.'
                    )
            elif aktual is not None:
                raise ValueError(
                    f'Nilai aktual {nama} harus None bila status bukan lengkap.'
                )
            if persen is not None:
                if (status != StatusDataNutrisi.lengkap
                        or aktual is None or target is None or target <= 0):
                    raise ValueError(
                        f'Persentase {nama} hanya valid bila status lengkap '
                        'dan nilai aktual serta target tersedia.'
                    )
        return self


class TargetAnggota(BaseModel):
    nama: str
    umur: int
    gender: str
    kelompok_akg: str
    bb: float
    tb: float
    aktivitas: str
    bmi: float
    status_gizi: str
    energi: float
    energi_akg: float
    protein: float
    dasar: str
    faktor_porsi: float
    z_bb_u: float | None = None
    z_tb_u: float | None = None
    z_imt_u: float | None = None
    alergi: list[str] = Field(default_factory=list)


class RencanaKeluarga(BaseModel):
    status: Literal['ok', 'infeasible']
    slot_wajib: list[str] = Field(default_factory=list)
    target: dict = Field(default_factory=dict)
    anggaran_per_porsi: float = 0
    waktu_makan: list[WaktuMakan] = Field(default_factory=list)
    selingan: list[SelinganItem] = Field(default_factory=list)
    total_biaya_harian: float = 0
    anggaran_harian: float = 0
    patuh_anggaran: bool = False
    peringatan: list[str] = Field(default_factory=list)
    penyesuaian: list[str] = Field(default_factory=list)
    variasi: float = 1.0
    alasan: str | None = None
    saran: str | None = None
    # B5: detail penjelasan infeasible (angka minimum & slot yang gagal).
    minimum_dibutuhkan: int | None = None
    slot_ditinggalkan: list[str] = Field(default_factory=list)
    ringkasan_nutrisi_harian: RingkasanNutrisiHarian | None = None


class RencanaKelompok(BaseModel):
    level: str
    label: str
    siswa: int
    anggaran_per_porsi: float
    target_kcal: float
    target_protein: float
    paket: list[ItemPaket] = Field(default_factory=list)
    ringkas: RingkasanPaket | None = None
    biaya_batch: float = 0
    anggaran_batch: float = 0
    minimum_dibutuhkan: float | None = None


class RencanaSppg(BaseModel):
    status: Literal['ok', 'infeasible']
    sekolah: str = ''
    wilayah: str = ''
    total_siswa: int = 0
    total_biaya: float = 0
    alergi: list[str] = Field(default_factory=list)
    kelompok: list[RencanaKelompok] = Field(default_factory=list)
    peringatan: list[str] = Field(default_factory=list)
    alasan: str | None = None
    saran: str | None = None


class DaftarBelanjaBaris(BaseModel):
    ingredient_id: int | None = None
    nama_bahan: str
    kategori: str | None = None
    gram: float
    kg: float
    biaya: float


class DaftarBelanja(BaseModel):
    label: str
    faktor_porsi: float
    baris: list[DaftarBelanjaBaris] = Field(default_factory=list)
    total_biaya: float = 0
    peringatan: list[str] = Field(default_factory=list)


class RekomendasiRespons(BaseModel):
    model_config = ConfigDict(extra='allow')

    keluarga: RencanaKeluarga | None = None
    sppg: RencanaSppg | None = None
    belanja: DaftarBelanja | None = None
    sumber_data: dict = Field(default_factory=dict)
