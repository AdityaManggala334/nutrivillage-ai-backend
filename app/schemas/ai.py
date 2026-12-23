"""Skema endpoint LLM (FR-11: penjelasan menu setelah peringkat SAW)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class AiExplainByIdRequest(BaseModel):
    """C1 (FR-11 revisi): klien hanya mengirim `recipe_id`.

    Semua konteks prompt (nama, bahan, gizi, harga) diambil backend dari
    database. Ini menghapus dua risiko sekaligus: prompt injection lewat teks
    yang dikirim klien, dan angka yang tidak cocok dengan data menu.
    """

    recipe_id: int = Field(gt=0)
    # Konteks tambahan yang tidak ada di database (dibatasi panjangnya).
    audience: str | None = Field(default=None, max_length=80)
    budget: float | None = Field(default=None, ge=0)


class AiExplainRequest(BaseModel):
    """Konteks menu yang akan dijelaskan.

    Sengaja hanya menerima ringkasan (bukan seluruh objek resep) agar endpoint
    tetap ringan dipakai mesin rekomendasi mana pun — termasuk SAW versi baru.
    """

    recipe_name: str = Field(min_length=1, max_length=120)
    ingredients: list[str] = Field(default_factory=list, max_length=30)
    calories: float | None = Field(default=None, ge=0, le=10000)
    protein: float | None = Field(default=None, ge=0, le=500)
    estimated_cost: float | None = Field(default=None, ge=0)
    budget: float | None = Field(default=None, ge=0)
    audience: str | None = Field(default=None, max_length=80)
    recipe_id: int | None = Field(default=None, gt=0)
    # Simpan hasil ke tabel `llm_explanations` (bisa dimatikan untuk uji cepat).
    save: bool = True
    # Metadata kualitas/provenansi dari respons engine (opsional, additif).
    gizi_meta: dict | None = None
    sumber_meta: dict | None = None

    @field_validator("ingredients")
    @classmethod
    def _batasi_panjang_bahan(cls, nilai: list[str]) -> list[str]:
        """Batas per item, bukan hanya jumlah item: nilai ini masuk ke prompt LLM."""
        if any(len(item) > 80 for item in nilai):
            raise ValueError("Nama bahan maksimal 80 karakter.")
        return [item.strip() for item in nilai]


class AiExplainResponse(BaseModel):
    explanation: str
    model: str
    source: Literal["llm", "fallback", "cache"]
    latency_ms: int
    saved_id: int | None = None
    # C1: recipe_id yang dijelaskan, untuk menautkan cache di UI.
    recipe_id: int | None = None


class AiHealthResponse(BaseModel):
    status: Literal["ok", "disabled", "unreachable"]
    base_url: str
    model: str
    models: list[str] = Field(default_factory=list)
    latency_ms: int
    detail: str | None = None

class AiExplainPlanRequest(BaseModel):
    """FR-03: narasi satu paket makan penuh dari hasil engine.

    Angka dikirim frontend dari respons engine yang sama yang ditampilkan
    di layar, sehingga narasi tidak bisa berbeda dengan tampilan.
    """
    n_waktu_makan: int = Field(ge=1, le=5)
    # Konteks SPPG (opsional): bila diisi, narasi menjelaskan satu porsi MBG
    # untuk kelompok penerima manfaat, bukan rencana harian keluarga.
    kelompok: str | None = Field(default=None, max_length=80)
    jumlah_penerima: int | None = Field(default=None, ge=1, le=100000)
    energi_pct: float | None = Field(default=None, ge=0, le=500)
    protein_pct: float | None = Field(default=None, ge=0, le=500)
    total_biaya: float | None = Field(default=None, ge=0)
    anggaran: float | None = Field(default=None, ge=0)
    daftar_menu: list[str] = Field(default_factory=list, max_length=8)
    # Metadata kualitas/provenansi paket (opsional, additif).
    kualitas_gizi: dict | None = None
    gizi_meta: dict | None = None
    sumber_meta: dict | None = None
