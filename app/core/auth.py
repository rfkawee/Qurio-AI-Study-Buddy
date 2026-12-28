import logging
from functools import lru_cache
from typing import Optional

import httpx
import jwt
from fastapi import Header, HTTPException

from app.config import settings

logger = logging.getLogger(__name__)

GUEST_MEMBER_ID = "MBR-GUEST"
ASYMMETRIC_ALGORITHMS = ["ES256", "RS256", "EdDSA"]
SUPABASE_TIMEOUT_SECONDS = 10


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _auth_service_error() -> HTTPException:
    return HTTPException(status_code=500, detail="Layanan autentikasi sedang tidak dapat dihubungi.")


def is_supabase_configured() -> bool:
    return bool(settings.SUPABASE_URL and settings.SUPABASE_ANON_KEY)


def member_id_from_uid(uid: str) -> str:
    """Member ID dari UID Supabase. Harus identik dengan generateMemberId() di src/lib/auth.ts."""
    return f"MBR-{uid.replace('-', '')[:8].upper()}"


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> jwt.PyJWKClient:
    """Klien kunci publik Supabase; hanya meng-cache kunci publik, bukan data pengguna."""
    return jwt.PyJWKClient(jwks_url, timeout=SUPABASE_TIMEOUT_SECONDS)


def _verify_with_jwks(token: str, auth_url: str) -> Optional[str]:
    """Verifikasi lokal token bertanda tangan asimetris memakai kunci publik proyek."""
    try:
        signing_key = _jwks_client(f"{auth_url}/.well-known/jwks.json").get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=ASYMMETRIC_ALGORITHMS,
            audience="authenticated",
            options={"require": ["exp", "sub"]},
        )
        return claims["sub"]
    except jwt.PyJWKClientConnectionError as e:
        logger.error(f"Gagal mengambil JWKS Supabase: {e}")
        raise _auth_service_error() from e


def _verify_with_supabase(token: str, auth_url: str) -> Optional[str]:
    """Verifikasi token HS256 (kunci JWT lama) langsung ke Supabase, tanpa menyimpan JWT secret."""
    try:
        res = httpx.get(
            f"{auth_url}/user",
            headers={"apikey": settings.SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"},
            timeout=SUPABASE_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as e:
        logger.error(f"Gagal menghubungi Supabase Auth: {e}")
        raise _auth_service_error() from e

    if res.status_code in (401, 403):
        return None
    if res.status_code != 200:
        logger.error(f"Supabase Auth merespons HTTP {res.status_code} saat verifikasi token.")
        raise _auth_service_error()
    return res.json().get("id")


def verify_supabase_token(token: str) -> str:
    """Mengembalikan UID Supabase dari access token yang sah; HTTP 401 jika tidak valid."""
    auth_url = f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1"
    try:
        algorithm = jwt.get_unverified_header(token).get("alg")
        if algorithm in ASYMMETRIC_ALGORITHMS:
            uid = _verify_with_jwks(token, auth_url)
        else:
            uid = _verify_with_supabase(token, auth_url)
    except jwt.PyJWTError as e:
        logger.warning(f"Token Supabase ditolak: {e}")
        raise _unauthorized("Sesi tidak valid atau telah berakhir. Silakan masuk kembali.") from e

    if not uid:
        raise _unauthorized("Sesi tidak valid atau telah berakhir. Silakan masuk kembali.")
    return uid


def get_current_member_id(
    x_member_id: Optional[str] = Header(None, alias="X-Member-Id"),
    authorization: Optional[str] = Header(None)
) -> str:
    """
    Menentukan member_id dari request.
    1. Bearer token: diverifikasi ke Supabase, member_id diturunkan dari UID.
    2. Tanpa kredensial (atau eksplisit MBR-GUEST): akun tamu bersama, hanya pada mode development.
       Di production ditolak karena dokumen tamu saling terlihat.
    3. X-Member-Id: hanya dipercaya pada mode development tanpa Supabase, karena
       header ini dapat diisi bebas oleh klien. Selain itu ditolak dengan HTTP 401.
    """
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise _unauthorized("Header Authorization tidak valid.")
        if not is_supabase_configured():
            raise _unauthorized("Supabase belum dikonfigurasi di server sehingga token tidak dapat diverifikasi.")
        return member_id_from_uid(verify_supabase_token(token.strip()))

    claimed_id = (x_member_id or "").strip()
    is_guest = not claimed_id or claimed_id == GUEST_MEMBER_ID
    if is_guest and settings.APP_ENV == "development":
        return GUEST_MEMBER_ID

    if is_guest or is_supabase_configured() or settings.APP_ENV != "development":
        raise _unauthorized("Autentikasi diperlukan. Silakan masuk kembali.")
    return claimed_id if claimed_id.startswith("MBR-") else f"MBR-{claimed_id[:8].upper()}"
