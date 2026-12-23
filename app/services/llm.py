"""Klien LLM untuk penjelasan menu (endpoint OpenAI-compatible).

Satu implementasi dipakai untuk **LLM lokal** (Ollama) maupun **API cloud**
(Grok/xAI, Gemini mode OpenAI-compatible) — cukup mengubah environment:

    LLM_BASE_URL  LLM_API_KEY  LLM_MODEL  LLM_TIMEOUT_SECONDS

Tidak ada dependensi baru: HTTP memakai `urllib.request` dari standard library.
Bila LLM tidak dikonfigurasi / gagal / timeout, fungsi mengembalikan teks
fallback sehingga aplikasi tetap berjalan (source="fallback").
"""

from __future__ import annotations

import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Literal

from app.core.config import settings
from app.services.data_quality import LABEL_STATUS

logger = logging.getLogger(__name__)

Source = Literal["llm", "fallback"]

SYSTEM_PROMPT = (
    "Anda ahli gizi untuk program makan bergizi di Kabupaten Madiun. "
    "Tulis SATU paragraf penjelasan (maksimal 70 kata) dalam Bahasa Indonesia "
    "yang ramah dan informatif berdasarkan HANYA data yang diberikan. "
    "Jangan memakai markdown. Jangan mengubah/mengarang angka, sumber, atau "
    "status kualitas; estimasi, belum terverifikasi, belum diketahui, atau "
    "tidak tersedia tidak boleh disebut sebagai hasil pengukuran/terverifikasi. "
    "Jangan mengubah keputusan atau peringkat SAW. Jangan mengklaim bahan "
    "bebas alergen atau mudah ditemukan bila bukti tidak diberikan."
)


@dataclass(frozen=True)
class MenuContext:
    """Konteks ringkas sebuah menu untuk diminta penjelasannya."""

    recipe_name: str
    ingredients: tuple[str, ...] = ()
    calories: float | None = None
    protein: float | None = None
    estimated_cost: float | None = None
    budget: float | None = None
    audience: str | None = None
    # Metadata kualitas/provenansi dari backend (opsional, tidak mengubah angka).
    gizi_meta: dict | None = None
    sumber_meta: dict | None = None


@dataclass(frozen=True)
class LlmResult:
    text: str
    model: str
    source: Source
    latency_ms: int


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def is_configured() -> bool:
    return bool(settings.llm_base_url.strip())


def _base_url() -> str:
    return settings.llm_base_url.strip().rstrip("/")


def _completion_url() -> str:
    base = _base_url()
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _models_url() -> str:
    base = _base_url()
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return f"{base}/models"


def _headers() -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        # Sebagian penyedia (mis. Groq di balik Cloudflare) menolak
        # User-Agent bawaan Python-urllib dengan 403 Forbidden.
        "User-Agent": "NutriVillageAI/1.0",
    }
    if settings.llm_api_key.strip():
        headers["Authorization"] = f"Bearer {settings.llm_api_key.strip()}"
    return headers


def _rupiah(value: float) -> str:
    return "Rp" + f"{value:,.0f}".replace(",", ".")


def _label_status(status: str | None) -> str:
    return LABEL_STATUS.get(str(status or '').strip().lower(), "Belum diketahui")


def _baris_kualitas(meta: dict | None, *, judul: str = "Status kualitas gizi") -> list[str]:
    """Ringkas metadata per nutrien menjadi baris prompt/fallback."""
    if not isinstance(meta, dict) or not meta:
        return []
    status_per: list[str] = []
    detail: list[str] = []
    for nama, entri in meta.items():
        if isinstance(entri, dict) and entri.get('status'):
            status = str(entri['status'])
            status_per.append(f"{nama}: {_label_status(status)}")
            sumber = entri.get('source_ref') or entri.get('source_url')
            if entri.get('source'):
                sumber = f"{sumber} ({entri['source']})" if sumber else entri['source']
            if sumber:
                detail.append(f"{nama} sumber {sumber}")
            if entri.get('estimation_method'):
                detail.append(f"{nama} metode {entri['estimation_method']}")
            if entri.get('konversi_volume_1_1'):
                detail.append(f"{nama} dikonversi ml/gram 1:1 (tidak terverifikasi)")
        elif isinstance(entri, str) and entri in LABEL_STATUS:
            status_per.append(f"{nama}: {_label_status(entri)}")
    lines = []
    if status_per:
        lines.append(f"{judul}: " + "; ".join(status_per[:11]))
    if detail:
        lines.append("Jejak sumber/metode (hanya yang tercatat): " + "; ".join(detail[:8]))
    return lines


def _batasan_kualitas() -> str:
    return (
        "Patuhi: jangan mengubah/mengarang angka, sumber, atau status kualitas; "
        "jangan menyebut estimasi/belum terverifikasi/belum diketahui/tidak "
        "tersedia sebagai hasil pengukuran atau terverifikasi; jangan mengubah "
        "keputusan/peringkat SAW; jangan mengklaim bebas alergen atau ketersediaan "
        "lokal tanpa bukti yang diberikan."
    )


def _prompt(context: MenuContext) -> str:
    lines = [f"Menu: {context.recipe_name}"]
    if context.ingredients:
        lines.append("Bahan utama: " + ", ".join(context.ingredients[:10]))
    if context.calories is not None:
        lines.append(f"Energi per porsi: {context.calories:.0f} kkal")
    if context.protein is not None:
        lines.append(f"Protein per porsi: {context.protein:.0f} g")
    if context.estimated_cost is not None:
        lines.append(f"Estimasi biaya per porsi: {_rupiah(context.estimated_cost)}")
    if context.budget is not None:
        lines.append(f"Anggaran per porsi: {_rupiah(context.budget)}")
    if context.audience:
        lines.append(f"Sasaran penerima: {context.audience}")
    lines.extend(_baris_kualitas(context.gizi_meta))
    if isinstance(context.sumber_meta, dict) and context.sumber_meta:
        for kunci in ('data_status', 'source_recipe', 'cooking_method'):
            if context.sumber_meta.get(kunci):
                lines.append(f"{kunci}: {context.sumber_meta[kunci]}")
    lines.append(_batasan_kualitas())
    lines.append("Tulis penjelasan singkat dalam satu paragraf.")
    return "\n".join(lines)


def fallback_explanation(context: MenuContext) -> str:
    """Teks pengganti bila LLM tidak tersedia (tanpa klaim tanpa bukti)."""
    parts: list[str] = [f"{context.recipe_name} dipilih oleh mesin rekomendasi"]
    if context.audience:
        parts.append(f"untuk {context.audience}")
    sentence = " ".join(parts) + "."

    nutrition: list[str] = []
    if context.calories is not None:
        nutrition.append(f"{context.calories:.0f} kkal")
    if context.protein is not None:
        nutrition.append(f"{context.protein:.0f} g protein")
    if nutrition:
        sentence += " Angka gizi per porsi dari data tersedia: " + " dan ".join(nutrition) + "."

    baris_kualitas = _baris_kualitas(context.gizi_meta)
    if baris_kualitas:
        sentence += " " + baris_kualitas[0] + "."
        if len(baris_kualitas) > 1:
            sentence += " " + baris_kualitas[1] + "."
        status_meta = [
            str(v.get('status')) for v in (context.gizi_meta or {}).values()
            if isinstance(v, dict)
        ]
        if any(s != 'verified' for s in status_meta):
            sentence += " Status tersebut bukan klaim hasil pengukuran."
    else:
        sentence += " Status verifikasi gizi tidak disertakan; angka bukan klaim hasil pengukuran."

    if context.estimated_cost is not None:
        money = f"Estimasi biayanya {_rupiah(context.estimated_cost)} per porsi"
        if context.budget is not None:
            status = "masih dalam" if context.estimated_cost <= context.budget else "sedikit di atas"
            money += f", {status} anggaran {_rupiah(context.budget)} per porsi"
        sentence += " " + money + "."

    sentence += (
        " Nilai mengikuti data yang tersedia di basis data; status kualitas "
        "perlu diperiksa sebelum dijadikan acuan."
    )
    return sentence


def _extract_text(body: object) -> str:
    """Ambil teks dari respons OpenAI-compatible (Ollama/xAI/Gemini)."""
    if not isinstance(body, dict):
        raise ValueError("Respons LLM bukan objek JSON")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("Respons LLM tidak memiliki 'choices'")
    first = choices[0]
    if not isinstance(first, dict):
        raise ValueError("Format 'choices' tidak dikenali")
    message = first.get("message")
    if not isinstance(message, dict):
        raise ValueError("Respons LLM tidak memiliki 'message'")
    content = message.get("content")

    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        # Sebagian penyedia mengirim bagian-bagian (multimodal).
        texts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        return "".join(texts).strip()
    return ""


def generate_explanation(context: MenuContext) -> LlmResult:
    """Minta penjelasan ke LLM; selalu mengembalikan hasil (fallback bila gagal)."""
    started = time.perf_counter()

    if not is_configured():
        return LlmResult(
            text=fallback_explanation(context),
            model="fallback",
            source="fallback",
            latency_ms=_elapsed_ms(started),
        )

    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _prompt(context)},
        ],
        "temperature": 0.3,
        "max_tokens": 120,
        "stream": False,
    }
    request = urllib.request.Request(
        _completion_url(),
        data=json.dumps(payload).encode("utf-8"),
        headers=_headers(),
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=settings.llm_timeout_seconds) as response:
            body = json.loads(response.read().decode("utf-8"))
        text = _extract_text(body)
        if not text:
            raise ValueError("Teks penjelasan kosong")
        return LlmResult(
            text=text,
            model=settings.llm_model,
            source="llm",
            latency_ms=_elapsed_ms(started),
        )
    except (OSError, ValueError, http.client.HTTPException) as exc:
        logger.warning("LLM tidak dapat dipakai (%s) — memakai teks fallback", exc)
        return LlmResult(
            text=fallback_explanation(context),
            model="fallback",
            source="fallback",
            latency_ms=_elapsed_ms(started),
        )


def check_health() -> dict[str, object]:
    """Cek apakah endpoint LLM dapat dijangkau (untuk bukti integrasi)."""
    started = time.perf_counter()

    if not is_configured():
        return {
            "status": "disabled",
            "base_url": "",
            "model": settings.llm_model,
            "models": [],
            "latency_ms": _elapsed_ms(started),
            "detail": "LLM_BASE_URL belum diisi — endpoint memakai teks fallback.",
        }

    request = urllib.request.Request(_models_url(), headers=_headers(), method="GET")
    try:
        timeout = min(settings.llm_timeout_seconds, 10.0)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        raw_models = body.get("data") if isinstance(body, dict) else None
        if not isinstance(raw_models, list):
            # Ollama mengembalikan `data: null` saat belum ada model terunduh.
            raw_models = []
        models = [
            str(item.get("id"))
            for item in raw_models
            if isinstance(item, dict) and item.get("id")
        ]
        return {
            "status": "ok",
            "base_url": _base_url(),
            "model": settings.llm_model,
            "models": models,
            "latency_ms": _elapsed_ms(started),
            "detail": None,
        }
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return {
            "status": "unreachable",
            "base_url": _base_url(),
            "model": settings.llm_model,
            "models": [],
            "latency_ms": _elapsed_ms(started),
            "detail": str(exc)[:200],
        }

@dataclass(frozen=True)
class PlanContext:
    """Konteks ringkas satu paket makan penuh (FR-03: narasi hasil engine)."""
    total_biaya: float | None = None
    anggaran: float | None = None
    energi_pct: float | None = None
    protein_pct: float | None = None
    daftar_menu: tuple[str, ...] = ()
    n_waktu_makan: int = 0
    # Paket MBG SPPG: satu porsi untuk satu kelompok penerima, bukan sehari keluarga.
    kelompok: str | None = None
    jumlah_siswa: int | None = None
    target_kcal: float | None = None
    target_protein: float | None = None
    # Metadata kualitas/provenansi paket (opsional, additif).
    kualitas_gizi: dict | None = None
    sumber_meta: dict | None = None

    @property
    def is_sppg(self) -> bool:
        return self.kelompok is not None


def _plan_prompt(context: PlanContext) -> str:
    if context.is_sppg:
        return _plan_prompt_sppg(context)
    lines = [
        f"Paket makan {context.n_waktu_makan} waktu untuk satu hari keluarga.",
        "Menu per waktu makan:",
    ]
    lines.extend(f"- {row}" for row in context.daftar_menu[:6])
    if context.energi_pct is not None:
        lines.append(f"Pemenuhan energi: {context.energi_pct:.0f}% dari target harian")
    if context.protein_pct is not None:
        lines.append(f"Pemenuhan protein: {context.protein_pct:.0f}% dari target harian")
    if context.total_biaya is not None:
        lines.append(f"Total biaya: {_rupiah(context.total_biaya)}")
    if context.anggaran is not None:
        lines.append(f"Anggaran harian: {_rupiah(context.anggaran)}")
    lines.extend(_baris_kualitas(context.kualitas_gizi or context.sumber_meta))
    lines.append(_batasan_kualitas())
    lines.append(
        "Tulis 2-3 kalimat: jelaskan kombinasi ini berdasarkan data gizi dan "
        "anggaran di atas. Jangan mengarang angka di luar data di atas."
    )
    return "\n".join(lines)


def _plan_prompt_sppg(context: PlanContext) -> str:
    """Prompt paket MBG: satu porsi untuk satu kelompok penerima manfaat."""
    lines = [
        f"Paket Makan Bergizi Gratis (MBG) untuk {context.kelompok}.",
        "Ini SATU porsi sekali makan, bukan rencana harian keluarga.",
    ]
    if context.jumlah_siswa:
        lines.append(f"Jumlah penerima: {context.jumlah_siswa} siswa")
    if context.daftar_menu:
        lines.append("Komponen paket:")
        lines.extend(f"- {row}" for row in context.daftar_menu[:6])
    if context.energi_pct is not None:
        lines.append(f"Pemenuhan energi: {context.energi_pct:.0f}% dari target porsi")
    if context.protein_pct is not None:
        lines.append(f"Pemenuhan protein: {context.protein_pct:.0f}% dari target porsi")
    if context.total_biaya is not None:
        lines.append(f"Biaya bahan: {_rupiah(context.total_biaya)} per porsi")
    if context.anggaran is not None:
        lines.append(f"Anggaran: {_rupiah(context.anggaran)} per porsi")
    lines.extend(_baris_kualitas(context.kualitas_gizi or context.sumber_meta))
    lines.append(_batasan_kualitas())
    lines.append(
        "Tulis 2-3 kalimat untuk petugas SPPG berdasarkan data di atas. "
        "Sebutkan komponen utamanya tanpa mengarang angka, status, atau sumber."
    )
    return "\n".join(lines)


def _plan_fallback_sppg(context: PlanContext) -> str:
    """Fallback narasi paket MBG, satu porsi untuk satu kelompok penerima."""
    kalimat = [
        f"Paket MBG untuk {context.kelompok} ini disusun sebagai satu porsi sekali "
        "makan, bukan rencana harian keluarga."
    ]
    if context.energi_pct is not None:
        protein = f" dan {context.protein_pct:.0f}% protein" if context.protein_pct else ""
        kalimat.append(
            f"Energinya mencapai sekitar {context.energi_pct:.0f}% target porsi{protein}."
        )
    if context.total_biaya is not None and context.anggaran is not None:
        status = "masih dalam" if context.total_biaya <= context.anggaran else "sedikit di atas"
        kalimat.append(
            f"Biaya bahan {_rupiah(context.total_biaya)} per porsi, {status} pagu "
            f"{_rupiah(context.anggaran)} per porsi."
        )
    if context.daftar_menu:
        kunci = ", ".join(row.split(":")[-1].strip() for row in context.daftar_menu[:3])
        kalimat.append(f"Komponen utamanya {kunci}.")
    kualitas = _baris_kualitas(context.kualitas_gizi or context.sumber_meta)
    if kualitas:
        kalimat.append(kualitas[0] + ".")
    else:
        kalimat.append(
            "Status verifikasi gizi tidak disertakan; angka bukan klaim hasil pengukuran."
        )
    kalimat.append("Petugas perlu memeriksa status kualitas data sebelum menjalankannya.")
    return " ".join(kalimat)


def plan_fallback(context: PlanContext) -> str:
    """Narasi pengganti bila LLM tidak tersedia (tetap informatif)."""
    if context.is_sppg:
        return _plan_fallback_sppg(context)
    kalimat = [
        f"Paket {context.n_waktu_makan} waktu makan ini disusun oleh mesin "
        "rekomendasi dari data gizi dan harga yang tersedia."
    ]
    if context.total_biaya is not None and context.anggaran is not None:
        status = "masih dalam" if context.total_biaya <= context.anggaran else "sedikit di atas"
        kalimat.append(
            f"Total biayanya {_rupiah(context.total_biaya)}, {status} anggaran "
            f"{_rupiah(context.anggaran)}."
        )
    if context.energi_pct is not None:
        kalimat.append(
            f"Pemenuhan energi sekitar {context.energi_pct:.0f}% dari target harian"
            + (f" dan protein {context.protein_pct:.0f}%." if context.protein_pct is not None else ".")
        )
    if context.daftar_menu:
        kunci = ", ".join(
            context.daftar_menu[0].split(": ")[-1].split(", ")[:3]
        )
        kalimat.append(f"Menu utamanya antara lain {kunci}.")
    kualitas = _baris_kualitas(context.kualitas_gizi or context.sumber_meta)
    if kualitas:
        kalimat.append(kualitas[0] + ".")
    else:
        kalimat.append(
            "Status verifikasi gizi tidak disertakan; angka bukan klaim hasil pengukuran."
        )
    return " ".join(kalimat)


def generate_plan_explanation(context: PlanContext) -> LlmResult:
    """Narasi satu paket makan penuh; fallback bila LLM tidak tersedia."""
    started = time.perf_counter()
    if not is_configured():
        return LlmResult(
            text=plan_fallback(context),
            model="fallback",
            source="fallback",
            latency_ms=_elapsed_ms(started),
        )
    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _plan_prompt(context)},
        ],
        "temperature": 0.3,
        "max_tokens": 160,
        "stream": False,
    }
    request = urllib.request.Request(
        _completion_url(),
        data=json.dumps(payload).encode("utf-8"),
        headers=_headers(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=settings.llm_timeout_seconds) as response:
            body = json.loads(response.read().decode("utf-8"))
        text = _extract_text(body)
        if not text:
            raise ValueError("Teks penjelasan kosong")
        return LlmResult(
            text=text,
            model=settings.llm_model,
            source="llm",
            latency_ms=_elapsed_ms(started),
        )
    except (OSError, ValueError, http.client.HTTPException) as exc:
        logger.warning("LLM tidak dapat dipakai (%s) - memakai teks fallback", exc)
        return LlmResult(
            text=plan_fallback(context),
            model="fallback",
            source="fallback",
            latency_ms=_elapsed_ms(started),
        )
