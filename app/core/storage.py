import logging
from typing import Optional
from urllib.parse import parse_qs, quote, urlsplit

import httpx
from fastapi import HTTPException

from app.config import settings

logger = logging.getLogger(__name__)

BUCKET = "documents"
STORAGE_TIMEOUT_SECONDS = 30


def uses_supabase_storage() -> bool:
    return settings.STORAGE_BACKEND == "supabase"


def object_path(member_id: str, document_id: str, ext: str) -> str:
    """Path berkas selalu diawali member_id sehingga pengguna hanya bisa menunjuk berkasnya sendiri."""
    return f"{member_id}/{document_id}{ext}"


def max_file_bytes() -> int:
    return settings.MAX_FILE_SIZE_MB * 1024 * 1024


def file_too_large() -> HTTPException:
    return HTTPException(
        status_code=413,
        detail=f"Ukuran berkas melebihi batas maksimum {settings.MAX_FILE_SIZE_MB} MB."
    )


def _storage_error(action: str, reason: object) -> HTTPException:
    logger.error(f"Supabase Storage gagal {action}: {reason}")
    return HTTPException(status_code=500, detail="Penyimpanan berkas sedang bermasalah. Silakan coba lagi.")


def _url(route: str, path: str) -> str:
    return f"{settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{route}{BUCKET}/{quote(path)}"


def _headers() -> dict[str, str]:
    key = settings.SUPABASE_SERVICE_ROLE_KEY
    return {"apikey": key, "Authorization": f"Bearer {key}"}


def create_upload_token(path: str) -> str:
    """Token sekali pakai agar browser dapat mengunggah langsung ke Storage."""
    try:
        res = httpx.post(_url("upload/sign/", path), headers=_headers(), json={}, timeout=STORAGE_TIMEOUT_SECONDS)
        res.raise_for_status()
        return parse_qs(urlsplit(res.json()["url"]).query)["token"][0]
    except (httpx.HTTPError, KeyError, ValueError) as e:
        raise _storage_error("membuat tautan unggah", e) from e


def download(path: str) -> Optional[bytes]:
    """Mengunduh berkas; None jika tidak ada, HTTP 413 jika melebihi batas ukuran."""
    try:
        with httpx.stream("GET", _url("", path), headers=_headers(), timeout=STORAGE_TIMEOUT_SECONDS) as res:
            # Storage memakai 400 maupun 404 untuk objek yang tidak ada
            if res.status_code in (400, 404):
                return None
            res.raise_for_status()
            data = bytearray()
            for part in res.iter_bytes():
                data.extend(part)
                if len(data) > max_file_bytes():
                    raise file_too_large()
            return bytes(data)
    except httpx.HTTPError as e:
        raise _storage_error("mengunduh berkas", e) from e


def delete(path: str) -> None:
    """Menghapus berkas. Kegagalan hanya dicatat agar tidak menghalangi penghapusan data."""
    try:
        httpx.delete(_url("", path), headers=_headers(), timeout=STORAGE_TIMEOUT_SECONDS).raise_for_status()
    except httpx.HTTPError as e:
        logger.warning(f"Gagal menghapus berkas {path} dari Supabase Storage: {e}")
