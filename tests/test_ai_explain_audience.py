"""Penjelasan ber-audiens (mis. petugas SPPG) tidak boleh memakai cache keluarga.

Cache `llm_explanations` hanya menyimpan teks, tanpa audiens. Tanpa penjagaan,
halaman SPPG bisa menampilkan narasi "untuk keluargamu". Uji ini memastikan
permintaan ber-audiens melewati cache dan tidak menimpa cache bersama.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _Query:
    def __init__(self, *, cache: bool) -> None:
        self.cache = cache

    def filter(self, *args, **kwargs) -> "_Query":
        return self

    def order_by(self, *args, **kwargs) -> "_Query":
        return self

    def all(self) -> list[object]:
        return []

    def first(self) -> object | None:
        assert not self.cache, "cache keluarga tidak boleh dibaca untuk audiens lain"
        return None


class _Db:
    def __init__(self) -> None:
        self.recipe = SimpleNamespace(id=32, name="Nasi Putih", estimated_cost=778.0)
        self.rows: list[object] = []

    def get(self, model: object, ident: object) -> object:
        return self.recipe

    def query(self, *entities: object) -> _Query:
        from app.models.planning import LlmExplanation

        return _Query(cache=any(entity is LlmExplanation for entity in entities))

    def add(self, row: object) -> None:
        self.rows.append(row)

    def commit(self) -> None:
        pass

    def refresh(self, row: object) -> None:
        pass


def test_audiens_melewati_cache_dan_tidak_menimpanya(monkeypatch) -> None:
    # Impor di dalam test: modul app sudah diimpor test lain dengan DATABASE_URL
    # sementara, sehingga engine tidak terikat ke database default (MySQL).
    from app.routers import ai
    from app.schemas.ai import AiExplainByIdRequest
    from app.services import llm

    monkeypatch.setattr(
        llm,
        "generate_explanation",
        lambda context: llm.LlmResult(
            text=f"untuk {context.audience}",
            model="uji",
            source="llm",
            latency_ms=1,
        ),
    )
    db = _Db()

    hasil = ai.ai_explain_by_id(
        payload=AiExplainByIdRequest(recipe_id=32, audience="petugas SPPG"),
        db=db,  # type: ignore[arg-type]
        user=None,
    )

    assert hasil.explanation == "untuk petugas SPPG"
    assert hasil.saved_id is None
    assert db.rows == []
