"""Uji registrasi Petugas SPPG dua tahap (registrasi -> lengkapi profil)."""

from __future__ import annotations

import os
import tempfile

import pytest

DB_PATH = os.path.join(tempfile.gettempdir(), "nv_test_sppg.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["ENVIRONMENT"] = "development"

from fastapi.testclient import TestClient  # noqa: E402

from app.db.session import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import User  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _skema():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client():
    from app.core import ratelimit

    ratelimit.reset()
    with TestClient(app) as c:
        yield c


_CSRF: dict[str, str] = {}


def _h(token: str) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if token in _CSRF:
        headers["X-CSRF-Token"] = _CSRF[token]
    return headers


def _daftar_petugas(client: TestClient, email: str, password: str = "rahasia123"):
    r = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Petugas Uji",
            "email": email,
            "password": password,
            "role": "petugas_sppg",
            "phone": "081234567890",
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    _CSRF[data["token"]] = data.get("csrf_token") or ""
    return data


def test_registrasi_petugas_tanpa_nip_dan_pending(client):
    sesi = _daftar_petugas(client, "sppg-a@example.com")
    assert sesi["user"]["is_active"] is False
    assert sesi["user"]["sppg_officer"] is None
    assert sesi["token"]

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "sppg-a@example.com", "password": "rahasia123"},
    )
    assert login.status_code == 403
    assert "verifikasi" in login.json()["detail"].lower()


def test_lengkapi_profil_dan_aktifkan(client):
    sesi = _daftar_petugas(client, "sppg-b@example.com")
    token = sesi["token"]

    simpan = client.put(
        "/api/v1/account/sppg-profile",
        json={
            "nip": "199203152019032007",
            "sppg_unit": "SPPG Dolopo",
            "region": "Kec. Dolopo, Kab. Madiun",
            "position": "Ahli Gizi",
        },
        headers=_h(token),
    )
    assert simpan.status_code == 200, simpan.text
    assert simpan.json()["sppg_unit"] == "SPPG Dolopo"

    # Token pending tetap tidak boleh mengakses endpoint biasa.
    me = client.get("/api/v1/auth/me", headers=_h(token))
    assert me.status_code == 403

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == "sppg-b@example.com").one()
        user.is_active = True
        db.commit()
    finally:
        db.close()

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "sppg-b@example.com", "password": "rahasia123"},
    )
    assert login.status_code == 200, login.text
    assert login.json()["user"]["sppg_officer"]["nip"] == "199203152019032007"


def test_nip_duplikat_ditolak(client):
    sesi_a = _daftar_petugas(client, "sppg-c@example.com")
    sesi_b = _daftar_petugas(client, "sppg-d@example.com")
    profil = {
        "nip": "198001012005011001",
        "sppg_unit": "SPPG Uji",
        "region": "Kab. Madiun",
    }
    first = client.put(
        "/api/v1/account/sppg-profile",
        json=profil,
        headers=_h(sesi_a["token"]),
    )
    assert first.status_code == 200, first.text

    second = client.put(
        "/api/v1/account/sppg-profile",
        json=profil,
        headers=_h(sesi_b["token"]),
    )
    assert second.status_code == 409


def test_pengguna_biasa_tidak_boleh_isi_profil_sppg(client):
    daftar = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Pengguna Uji",
            "email": "sppg-e@example.com",
            "password": "rahasia123",
            "role": "user",
        },
    )
    assert daftar.status_code == 201, daftar.text
    token = daftar.json()["token"]

    r = client.put(
        "/api/v1/account/sppg-profile",
        json={"nip": "199901012020011002", "sppg_unit": "SPPG X", "region": "Madiun"},
        headers=_h(token),
    )
    assert r.status_code == 403
