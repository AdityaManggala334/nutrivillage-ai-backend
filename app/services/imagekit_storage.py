"""Penyimpanan surat tugas SPPG di ImageKit (privat).

File disimpan dengan `is_private_file=True` dan hanya diakses admin lewat
signed URL berumur pendek. URL publik ImageKit tidak pernah dikembalikan.
"""

from __future__ import annotations

from imagekitio import ImageKit
from imagekitio.models.UploadFileRequestOptions import UploadFileRequestOptions

from app.core.config import settings

SIGNED_URL_TTL_SECONDS = 3600


class ImageKitNotConfigured(RuntimeError):
    """Kredensial ImageKit belum diisi di environment."""


def configured() -> bool:
    return bool(
        settings.imagekit_private_key
        and settings.imagekit_public_key
        and settings.imagekit_url_endpoint
    )


def _client() -> ImageKit:
    if not configured():
        raise ImageKitNotConfigured("ImageKit belum dikonfigurasi di server.")
    return ImageKit(
        private_key=settings.imagekit_private_key,
        public_key=settings.imagekit_public_key,
        url_endpoint=settings.imagekit_url_endpoint,
    )


def upload_letter(file_bytes: bytes, file_name: str) -> tuple[str, str]:
    """Unggah surat tugas; kembalikan (file_id, file_path).

    Memakai REST API langsung (requests), bukan SDK: `imagekitio` 4.2.0
    mengirim isi berkas rusak lewat MultipartEncoder (hanya 3 byte sampai).
    """
    if not configured():
        raise ImageKitNotConfigured("ImageKit belum dikonfigurasi di server.")
    import requests

    response = requests.post(
        "https://upload.imagekit.io/api/v1/files/upload",
        auth=(settings.imagekit_private_key, ""),
        files={"file": (file_name, file_bytes, "application/octet-stream")},
        data={
            "fileName": file_name,
            "folder": settings.imagekit_sppg_folder,
            "useUniqueFileName": "true",
            "isPrivateFile": "true",
        },
        timeout=60,
    )
    if response.status_code != 200:
        raise RuntimeError(f"ImageKit upload gagal (HTTP {response.status_code}).")
    payload = response.json()
    file_id, file_path = payload.get("fileId"), payload.get("filePath")
    if not file_id or not file_path:
        raise RuntimeError("ImageKit tidak mengembalikan file id/path.")
    return str(file_id), str(file_path)


def signed_letter_url(file_path: str) -> str:
    return _client().url(
        {
            "path": file_path,
            "signed": True,
            "expire_seconds": SIGNED_URL_TTL_SECONDS,
        }
    )


def delete_letter(file_id: str) -> None:
    """Hapus file lama; kegagalan diabaikan agar unggahan baru tetap tersimpan."""
    try:
        _client().delete_file(file_id)
    except Exception:  # noqa: BLE001 - pembersihan bersifat best-effort
        pass
