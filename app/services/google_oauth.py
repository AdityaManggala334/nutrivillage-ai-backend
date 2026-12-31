"""Verifikasi ID token Google OAuth (login dengan Google).

Token diverifikasi ke endpoint resmi Google `tokeninfo`, lalu klaim
audience/issuer/expiry/email_verified diperiksa ulang di sisi server.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from app.core.config import settings

TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
_ALLOWED_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


class GoogleOAuthConfigError(RuntimeError):
    """Kredensial Google belum dikonfigurasi pada backend."""


class GoogleOAuthError(ValueError):
    """ID token Google tidak valid atau gagal diverifikasi."""


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    name: str
    email_verified: bool


def _fetch_tokeninfo(id_token: str) -> dict:
    url = f"{TOKENINFO_URL}?{urllib.parse.urlencode({'id_token': id_token})}"
    try:
        with urllib.request.urlopen(url, timeout=8) as response:  # noqa: S310 - URL tetap https
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise GoogleOAuthError("Token Google tidak valid.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GoogleOAuthError("Gagal memverifikasi token Google.") from exc
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise GoogleOAuthError("Respons verifikasi Google tidak valid.") from exc
    if not isinstance(data, dict):
        raise GoogleOAuthError("Respons verifikasi Google tidak valid.")
    return data


def verify_google_id_token(id_token: str) -> GoogleIdentity:
    client_id = settings.google_client_id.strip()
    if not client_id:
        raise GoogleOAuthConfigError("Login Google belum dikonfigurasi di server.")

    claims = _fetch_tokeninfo(id_token)
    if str(claims.get("aud", "")) != client_id:
        raise GoogleOAuthError("Token Google ditujukan untuk aplikasi lain.")
    if str(claims.get("iss", "")) not in _ALLOWED_ISSUERS:
        raise GoogleOAuthError("Penerbit token Google tidak dikenali.")
    try:
        exp = int(claims.get("exp", 0))
    except (TypeError, ValueError) as exc:
        raise GoogleOAuthError("Masa berlaku token Google tidak valid.") from exc
    if exp <= int(time.time()):
        raise GoogleOAuthError("Token Google sudah kedaluwarsa.")
    verified = claims.get("email_verified")
    if not (verified is True or str(verified).lower() == "true"):
        raise GoogleOAuthError("Email akun Google belum terverifikasi.")
    sub = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().lower()
    if not sub or not email:
        raise GoogleOAuthError("Profil akun Google tidak lengkap.")
    name = str(claims.get("name") or email.split("@")[0]).strip()[:100] or "Pengguna Google"
    return GoogleIdentity(sub=sub, email=email, name=name, email_verified=True)
