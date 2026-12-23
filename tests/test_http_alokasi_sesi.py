"""Tahap 2b — validasi slot lewat endpoint HTTP nyata dengan service di-mock.

Memakai SQLite sementara di /tmp/opencode; database pengembangan tidak disentuh.
"""
from __future__ import annotations

import os

import pytest

DB_PATH = "/tmp/opencode/nv_test_http_alokasi_sesi.db"
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SEED_DEMO_ACCOUNTS"] = "0"

from fastapi.testclient import TestClient  # noqa: E402

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import recommendations as rec_mod  # noqa: E402

ANGGOTA = [{"name": "Budi", "age": 30, "gender": "laki-laki", "weight_kg": 65,
            "height_cm": 170, "activity_level": "sedang", "allergies": []}]
BASE = {"daily_budget": 50_000, "region": "Kabupaten Madiun",
        "members": ANGGOTA, "preferences": [], "allergies": [],
        "include_susu": True}


@pytest.fixture(scope="module", autouse=True)
def _skema():
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="module")
def token():
    from app.core import ratelimit

    ratelimit.reset()
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/register",
                   json={"name": "Uji Slot", "email": "slot.uji@contoh.id",
                         "password": "rahasia123", "role": "user"})
        if r.status_code not in (200, 201):
            r = c.post("/api/v1/auth/login",
                       json={"email": "slot.uji@contoh.id",
                             "password": "rahasia123"})
        assert r.status_code in (200, 201), r.text
        return r.json()["token"]


@pytest.fixture()
def client():
    from app.core import ratelimit

    ratelimit.reset()
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def mock_rencana(monkeypatch):
    panggilan = []

    def palsu(db, profil, mode):
        panggilan.append(profil)
        return {"status": "infeasible", "alasan": "mock uji tahap 2b"}

    monkeypatch.setattr(rec_mod, "_lengkap_rencana", palsu)
    return panggilan


def _kirim(client, token, **ubah):
    body = dict(BASE)
    body.update(ubah)
    return client.post("/api/v1/recommendations/keluarga",
                       headers={"Authorization": f"Bearer {token}"}, json=body)


INVALID = [
    ("duplikat", {"meal_slots": ["sarapan", "sarapan", "makan_malam"]}),
    ("slot asing", {"meal_slots": ["sarapan", "brunch", "makan_malam"]}),
    ("satu utama", {"meal_slots": ["makan_malam"]}),
    ("lebih dari lima entri", {"meal_slots": [
        "sarapan", "selingan_pagi", "makan_siang", "selingan_sore",
        "makan_malam", "makan_malam"]}),
    ("meals_per_day tidak konsisten", {
        "meal_slots": ["sarapan", "makan_siang", "makan_malam"],
        "meals_per_day": 5}),
    ("meals_per_day satu", {"meals_per_day": 1}),
    ("meal_slots kosong + meals_per_day satu", {
        "meal_slots": [], "meals_per_day": 1}),
]


@pytest.mark.parametrize("nama,ubah", INVALID, ids=[x[0] for x in INVALID])
def test_input_tidak_valid_422(client, token, mock_rencana, nama, ubah):
    r = _kirim(client, token, **ubah)
    assert r.status_code == 422, (nama, r.status_code, r.text)
    assert mock_rencana == [], "validasi harus gagal sebelum service dipanggil"


def test_dua_makan_utama_tanpa_selingan_diterima(client, token, mock_rencana):
    r = _kirim(client, token, meal_slots=["sarapan", "makan_malam"],
               meals_per_day=2)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["keluarga"]["status"] == "infeasible"
    assert data["keluarga"]["alasan"] == "mock uji tahap 2b"
    assert len(mock_rencana) == 1
    assert mock_rencana[0].counts["main_meals_count"] == 2
    assert mock_rencana[0].counts["snack_sessions_count"] == 0


def test_permintaan_valid_dengan_mock_sukses(client, token, mock_rencana):
    r = _kirim(client, token, meal_slots=list((
        "sarapan", "selingan_pagi", "makan_siang", "selingan_sore",
        "makan_malam")))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["keluarga"]["status"] == "infeasible"
    assert isinstance(data["sumber_data"], dict)
    assert mock_rencana[0].counts["total_meal_sessions"] == 5


def test_meals_per_day_tidak_dikirim_tetap_diterima(client, token, mock_rencana):
    assert "meals_per_day" not in BASE
    r = _kirim(client, token, meal_slots=["sarapan", "makan_malam"])
    assert r.status_code == 200, r.text
    assert mock_rencana[0].counts["total_meal_sessions"] == 2


def test_meal_slots_kosong_memakai_default_sesuai_kontrak(
        client, token, mock_rencana):
    r = _kirim(client, token, meals_per_day=5)
    assert r.status_code == 200, r.text
    counts = mock_rencana[0].counts
    assert counts["slots"] == (
        "sarapan", "selingan_pagi", "makan_siang", "selingan_sore",
        "makan_malam")
    assert counts["main_meals_count"] == 3
    assert counts["snack_sessions_count"] == 2
    assert counts["total_meal_sessions"] == 5


def test_tanpa_token_ditolak(client, mock_rencana):
    r = client.post("/api/v1/recommendations/keluarga", json={
        **BASE, "meal_slots": ["sarapan", "makan_malam"]})
    assert r.status_code == 401
    assert mock_rencana == []


def test_keluarga_dan_belanja_mempertahankan_kontrak_daftar_belanja(
        client, token, monkeypatch):
    from app.core import ratelimit
    from app.routers import recommendations as rec_mod
    from app.schemas.recommendation import DaftarBelanja, DaftarBelanjaBaris

    ratelimit.reset()

    def rencana_palsu(db, profil, mode):
        return {"status": "ok"}

    def belanja_palsu(db, profil, hasil):
        return DaftarBelanja(
            label="Satu hari (seluruh waktu makan)",
            faktor_porsi=3.21,
            baris=[DaftarBelanjaBaris(
                ingredient_id=1, nama_bahan="Beras giling, mentah",
                gram=642.0, kg=0.642, biaya=8325)],
            total_biaya=8325,
            peringatan=[],
        )

    monkeypatch.setattr(rec_mod, "_lengkap_rencana", rencana_palsu)
    monkeypatch.setattr(rec_mod.recommender, "belanja_keluarga", belanja_palsu)
    headers = {"Authorization": f"Bearer {token}"}
    body = dict(BASE)

    rk = client.post("/api/v1/recommendations/keluarga",
                     headers=headers, json=body)
    assert rk.status_code == 200, rk.text
    data = rk.json()
    assert data["keluarga"]["status"] == "ok"
    assert data["belanja"]["faktor_porsi"] == 3.21
    assert data["belanja"]["total_biaya"] == 8325
    assert data["belanja"]["baris"][0]["gram"] == 642.0

    rb = client.post("/api/v1/recommendations/belanja",
                     headers=headers, json=body)
    assert rb.status_code == 200, rb.text
    data_b = rb.json()
    assert data_b["faktor_porsi"] == 3.21
    assert data_b["total_biaya"] == 8325
    assert data_b["baris"][0]["nama_bahan"] == "Beras giling, mentah"
