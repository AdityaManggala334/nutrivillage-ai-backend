"""Uji unggah surat tugas SPPG + akses admin via signed URL ImageKit.

ImageKit di-mock: tidak ada panggilan jaringan pada test.
"""

from __future__ import annotations

import os
import tempfile

import pytest

DB_PATH = os.path.join(tempfile.gettempdir(), "nv_test_sppg.db")
os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SEED_DEMO_ACCOUNTS"] = "0"

from fastapi.testclient import TestClient  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db.session import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.services import imagekit_storage  # noqa: E402

PDF = b"%PDF-1.4\n% surat tugas uji\n"


@pytest.fixture(scope="module", autouse=True)
def _skema():
    import app.models  # noqa: F401

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client():
    from app.core import ratelimit

    ratelimit.reset()
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _mock_imagekit(monkeypatch):
    monkeypatch.setattr(imagekit_storage, "configured", lambda: True)
    monkeypatch.setattr(
        imagekit_storage,
        "upload_letter",
        lambda data, name: ("file-123", "/sppg-documents/surat.pdf"),
    )
    monkeypatch.setattr(
        imagekit_storage,
        "signed_letter_url",
        lambda path: "https://ik.imagekit.io/uji/surat.pdf?ik-t=1&ik-s=abc",
    )
    monkeypatch.setattr(imagekit_storage, "delete_letter", lambda file_id: None)


def _daftar_petugas(client: TestClient, email: str) -> str:
    r = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Petugas Uji",
            "email": email,
            "password": "rahasia123",
            "role": "petugas_sppg",
            "phone": "081234567890",
        },
    )
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    simpan = client.put(
        "/api/v1/account/sppg-profile",
        json={
            "nip": f"NIP-{email}",
            "sppg_unit": "SPPG Uji",
            "region": "Kab. Madiun",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert simpan.status_code == 200, simpan.text
    return token


def _admin_token(client: TestClient) -> str:
    db = SessionLocal()
    try:
        if db.query(User).filter(User.email == "admin-assignment@example.com").one_or_none() is None:
            db.add(
                User(
                    name="Admin Uji",
                    email="admin-assignment@example.com",
                    password_hash=hash_password("rahasia123"),
                    role=UserRole.ADMIN,
                    is_active=True,
                )
            )
            db.commit()
    finally:
        db.close()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "admin-assignment@example.com", "password": "rahasia123"},
    )
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _user_id(email: str) -> int:
    db = SessionLocal()
    try:
        return db.query(User).filter(User.email == email).one().id
    finally:
        db.close()


def test_upload_surat_tugas(client):
    token = _daftar_petugas(client, "sppg-surat@example.com")
    r = client.post(
        "/api/v1/sppg/upload-assignment",
        files={"file": ("surat.pdf", PDF, "application/pdf")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"success": True, "fileId": "file-123"}

    status_surat = client.get(
        "/api/v1/sppg/assignment-letter",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert status_surat.status_code == 200
    assert status_surat.json()["assignment_letter_file_id"] == "file-123"


def test_tolak_ukuran_dan_tipe(client):
    token = _daftar_petugas(client, "sppg-surat2@example.com")
    besar = b"%PDF" + b"x" * (2 * 1024 * 1024)
    r = client.post(
        "/api/v1/sppg/upload-assignment",
        files={"file": ("surat.pdf", besar, "application/pdf")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 413, r.text

    r = client.post(
        "/api/v1/sppg/upload-assignment",
        files={"file": ("surat.txt", b"halo", "text/plain")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 422, r.text

    # Ekstensi PDF tapi isi bukan PDF (mime dipalsukan).
    r = client.post(
        "/api/v1/sppg/upload-assignment",
        files={"file": ("surat.pdf", b"halo", "application/pdf")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 422, r.text


def test_hanya_admin_bisa_lihat(client):
    token = _daftar_petugas(client, "sppg-surat4@example.com")
    unggah = client.post(
        "/api/v1/sppg/upload-assignment",
        files={"file": ("surat.pdf", PDF, "application/pdf")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert unggah.status_code == 200, unggah.text
    user_id = _user_id("sppg-surat4@example.com")

    r = client.get(
        f"/api/v1/admin/sppg/{user_id}/view-assignment",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403

    admin = _admin_token(client)
    r = client.get(
        f"/api/v1/admin/sppg/{user_id}/view-assignment",
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["url"].startswith("https://ik.imagekit.io/")

    # Petugas lain yang belum mengunggah -> 404.
    lain = _daftar_petugas(client, "sppg-surat3@example.com")
    lain_id = _user_id("sppg-surat3@example.com")
    r = client.get(
        f"/api/v1/admin/sppg/{lain_id}/view-assignment",
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert r.status_code == 404
