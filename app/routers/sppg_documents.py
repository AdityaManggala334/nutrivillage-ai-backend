"""Unggah surat tugas Petugas SPPG dan akses dokumen oleh admin.

Dokumen bersifat privat: database hanya menyimpan file id/path ImageKit, dan
admin menerima signed URL berumur 1 jam setiap kali membuka dokumen.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user_pending, require_roles, verify_csrf, verify_csrf_pending
from app.core.security import utcnow
from app.db.session import get_db
from app.models.sppg import SppgOfficer
from app.models.user import User, UserRole
from app.schemas.auth import SppgOfficerOut
from app.services import imagekit_storage

router = APIRouter(tags=["sppg-documents"])

MAX_BYTES = 2 * 1024 * 1024
_ALLOWED_EXT = {".pdf", ".jpg", ".jpeg", ".png"}
# Validasi cukup ekstensi + signature byte awal (MVP). `content_type` klien
# tidak dipercaya karena bisa dipalsukan.
_SIGNATURES = {
    ".pdf": (b"%PDF",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
}


def _clean_name(raw: str | None) -> str:
    name = PurePosixPath((raw or "").replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("._")
    return name[:120] or "surat-tugas.pdf"


def _validate(name: str, data: bytes) -> str:
    ext = PurePosixPath(name).suffix.lower()
    if ext not in _ALLOWED_EXT:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Format surat tugas harus PDF, JPG, atau PNG.",
        )
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Berkas kosong.",
        )
    if not any(data.startswith(sig) for sig in _SIGNATURES[ext]):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Isi berkas tidak sesuai format PDF, JPG, atau PNG.",
        )
    return ext


@router.get("/sppg/assignment-letter", response_model=SppgOfficerOut)
def get_my_assignment_letter(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user_pending),
) -> SppgOfficerOut:
    """Status surat tugas milik petugas (tanpa URL/path)."""
    if user.role != UserRole.PETUGAS_SPPG or user.sppg_officer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Profil petugas SPPG belum lengkap.",
        )
    return SppgOfficerOut.model_validate(user.sppg_officer)


@router.post("/sppg/upload-assignment")
def upload_assignment_letter(
    file: UploadFile,
    db: Session = Depends(get_db),
    user: User = Depends(verify_csrf_pending),
) -> dict[str, object]:
    if user.role != UserRole.PETUGAS_SPPG:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hanya petugas SPPG yang dapat mengunggah surat tugas.",
        )
    officer = user.sppg_officer
    if officer is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Lengkapi profil SPPG terlebih dahulu sebelum mengunggah surat.",
        )
    if not imagekit_storage.configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Penyimpanan dokumen belum dikonfigurasi. Hubungi admin.",
        )

    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Ukuran surat tugas maksimal 2 MB.",
        )
    name = _clean_name(file.filename)
    _validate(name, data)

    try:
        file_id, file_path = imagekit_storage.upload_letter(data, name)
    except Exception as exc:  # noqa: BLE001 - jangan bocorkan detail internal
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Gagal mengunggah surat tugas. Coba lagi.",
        ) from exc

    old_id = officer.assignment_letter_file_id
    officer.assignment_letter_file_id = file_id
    officer.assignment_letter_path = file_path
    officer.assignment_letter_name = name
    officer.assignment_letter_uploaded_at = utcnow()
    db.commit()
    db.refresh(officer)

    if old_id and old_id != file_id:
        imagekit_storage.delete_letter(old_id)

    return {"success": True, "fileId": file_id}


@router.get("/admin/sppg/{user_id}/view-assignment")
def view_assignment_letter(
    user_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles(UserRole.ADMIN)),
) -> dict[str, str]:
    officer = db.scalar(select(SppgOfficer).where(SppgOfficer.user_id == user_id))
    if officer is None or not officer.assignment_letter_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Petugas belum mengunggah surat tugas.",
        )
    if not imagekit_storage.configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Penyimpanan dokumen belum dikonfigurasi.",
        )
    try:
        url = imagekit_storage.signed_letter_url(officer.assignment_letter_path)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Gagal membuat tautan dokumen.",
        ) from exc
    return {"url": url}
