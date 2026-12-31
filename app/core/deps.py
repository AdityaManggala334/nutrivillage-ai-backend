"""Dependensi FastAPI: sesi DB + pengguna terautentikasi (RBAC)."""

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token, decode_csrf_token
from app.db.session import get_db
from app.models.user import User, UserRole

bearer_scheme = HTTPBearer(auto_error=False)


def _authenticated_user(
    credentials: HTTPAuthorizationCredentials | None,
    db: Session,
    *,
    allow_inactive: bool = False,
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token autentikasi tidak ditemukan.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token tidak valid atau kedaluwarsa.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token tidak valid.",
        ) from exc

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Pengguna tidak ditemukan.",
        )
    if not user.is_active and not allow_inactive:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akun ini dinonaktifkan. Hubungi admin.",
        )
    if int(payload.get("tver", 0)) != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesi sudah dicabut. Silakan masuk kembali.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    return _authenticated_user(credentials, db)


def get_current_user_pending(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Petugas SPPG yang belum diverifikasi tetap boleh melengkapi profilnya."""
    return _authenticated_user(credentials, db, allow_inactive=True)


def require_roles(*roles: UserRole) -> Callable[[User], User]:
    """Guard RBAC: batasi endpoint ke peran tertentu."""

    allowed = set(roles)

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Akses ditolak untuk peran ini.",
            )
        return user

    return dependency


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """Variasi longgar: mengembalikan None bila tanpa/bermasalah (publik + login).

    Dipakai endpoint publik yang isinya disesuaikan per pengguna, misalnya
    daftar notifikasi (global) untuk tamu dan personal untuk pengguna login.
    """
    if credentials is None:
        return None
    payload = decode_access_token(credentials.credentials)
    if payload is None:
        return None
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        return None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        return None
    if int(payload.get("tver", 0)) != user.token_version:
        return None
    return user


def _check_csrf(request: Request, user: User) -> None:
    header = request.headers.get("x-csrf-token", "").strip()
    if not header:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF tidak ditemukan. Muat ulang halaman lalu coba lagi.",
        )
    payload = decode_csrf_token(header)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF tidak valid atau kedaluwarsa. Muat ulang halaman lalu coba lagi.",
        )
    if str(payload.get("sub")) != str(user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF bukan milik sesi ini.",
        )
    if int(payload.get("tver", 0)) != user.token_version:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF sudah dicabut. Silakan masuk kembali.",
        )


def verify_csrf(
    request: Request,
    user: User = Depends(get_current_user),
) -> User:
    """Guard CSRF untuk request mutasi (POST/PUT/PATCH/DELETE) dari browser.

    Wajib header `X-CSRF-Token` yang valid dan `sub`/`tver` cocok dengan
    pengguna pemilik access token. Token diterbitkan backend saat login dan
    disimpan frontend di cookie non-HttpOnly `nv_csrf`.
    """
    _check_csrf(request, user)
    return user


def verify_csrf_pending(
    request: Request,
    user: User = Depends(get_current_user_pending),
) -> User:
    """Seperti verify_csrf, tetapi mengizinkan petugas SPPG pending (is_active=0)
    melengkapi profil & mengunggah surat tugas."""
    _check_csrf(request, user)
    return user
