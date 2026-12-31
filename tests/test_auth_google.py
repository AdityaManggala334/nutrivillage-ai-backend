"""Uji login Google OAuth: verifikasi token, pendaftaran otomatis, & penautan akun."""

from __future__ import annotations

import os
import tempfile

import pytest

DB_PATH = os.path.join(tempfile.gettempdir(), "nv_test_auth_google.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["ENVIRONMENT"] = "development"

from fastapi.testclient import TestClient  # noqa: E402

from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services import google_oauth  # noqa: E402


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


def _identitas(monkeypatch, *, sub="google-sub-1", email="google1@example.com", name="Google Satu"):
    def fake(token: str):
        assert token == "x" * 60
        return google_oauth.GoogleIdentity(
            sub=sub, email=email, name=name, email_verified=True
        )

    monkeypatch.setattr("app.routers.auth.verify_google_id_token", fake)


def test_google_pertama_kali_membuat_akun_dan_sesi(client, monkeypatch):
    _identitas(monkeypatch)
    r = client.post("/api/v1/auth/google", json={"id_token": "x" * 60})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["user"]["email"] == "google1@example.com"
    assert data["user"]["role"] == "user"
    assert data["token"]

    # Panggilan kedua menautkan akun yang sama, bukan duplikat.
    r2 = client.post("/api/v1/auth/google", json={"id_token": "x" * 60})
    assert r2.status_code == 200
    assert r2.json()["user"]["id"] == data["user"]["id"]


def test_google_menautkan_akun_email_yang_sudah_ada(client, monkeypatch):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Akun Lama",
            "email": "lama@example.com",
            "password": "rahasia123",
            "role": "user",
        },
    )
    assert reg.status_code == 201, reg.text
    _identitas(monkeypatch, sub="google-lama", email="lama@example.com", name="Akun Lama")
    r = client.post("/api/v1/auth/google", json={"id_token": "x" * 60})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["id"] == reg.json()["user"]["id"]


def test_google_menolak_token_tidak_valid(client, monkeypatch):
    def gagal(_token: str):
        raise google_oauth.GoogleOAuthError("invalid")

    monkeypatch.setattr("app.routers.auth.verify_google_id_token", gagal)
    r = client.post("/api/v1/auth/google", json={"id_token": "x" * 60})
    assert r.status_code == 401


def test_google_503_bila_belum_dikonfigurasi(client, monkeypatch):
    def belum(_token: str):
        raise google_oauth.GoogleOAuthConfigError("belum")

    monkeypatch.setattr("app.routers.auth.verify_google_id_token", belum)
    r = client.post("/api/v1/auth/google", json={"id_token": "x" * 60})
    assert r.status_code == 503
