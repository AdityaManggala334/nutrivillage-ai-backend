"""Penjelasan LLM paket MBG: prompt & fallback harus paham konteks SPPG.

Tanpa panggilan jaringan. Membuktikan bahwa konteks kelompok penerima
mengalihkan narasi dari "keluarga/harian" ke paket MBG satu porsi, dan bahwa
konteks kosong tetap memakai cabang keluarga (kompatibel dengan perilaku lama).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.llm import PlanContext, _plan_prompt, plan_fallback  # noqa: E402


def test_konteks_sppg_dikenali() -> None:
    assert PlanContext(kelompok="SD kelas 1–3").is_sppg is True
    assert PlanContext(n_waktu_makan=3).is_sppg is False


def test_prompt_sppg_menyebut_porsi_bukan_harian() -> None:
    prompt = _plan_prompt(PlanContext(kelompok="SD kelas 1–3", jumlah_siswa=120))
    assert "MBG" in prompt
    assert "SATU porsi sekali makan" in prompt
    assert "rencana harian keluarga" in prompt


def test_prompt_keluarga_tetap_lama() -> None:
    prompt = _plan_prompt(PlanContext(n_waktu_makan=3))
    assert "keluarga" in prompt.lower()
    assert "MBG" not in prompt


def test_fallback_sppg_menyebut_kelompok_dan_pagu() -> None:
    hasil = plan_fallback(
        PlanContext(
            kelompok="SD kelas 1–3",
            energi_pct=92,
            protein_pct=91,
            total_biaya=7800,
            anggaran=8000,
            daftar_menu=("pokok: Nasi putih",),
        )
    )
    assert "SD kelas 1–3" in hasil
    assert "Rp7.800" in hasil
    assert "pagu Rp8.000" in hasil
    assert "sekali makan" in hasil


def test_fallback_keluarga_tetap_harian() -> None:
    hasil = plan_fallback(PlanContext(n_waktu_makan=3, energi_pct=95, protein_pct=100))
    assert "harian" in hasil
    assert "MBG" not in hasil
