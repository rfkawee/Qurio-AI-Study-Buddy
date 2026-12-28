import logging
import os
from typing import Dict, List, Union

import httpx
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.core import storage
from app.core.diagnostics import find_config_problems
from app.database import Base, engine

logger = logging.getLogger(__name__)

CHECK_TIMEOUT_SECONDS = 10

# Potongan pesan PostgreSQL/Supabase dan artinya bagi pemilik situs
DATABASE_HINTS = (
    ("password authentication failed", "Kata sandi pada DATABASE_URL salah."),
    ("not found", "Proyek pada DATABASE_URL tidak ditemukan. Periksa nama pengguna dan region pada alamatnya."),
    ("could not translate host name", "Alamat server pada DATABASE_URL salah."),
    ("timeout", "Server database tidak merespons. Periksa apakah proyek Supabase sedang dijeda."),
)


def _check_database() -> str:
    try:
        missing = sorted(set(Base.metadata.tables) - set(inspect(engine).get_table_names()))
    except SQLAlchemyError as e:
        logger.error(f"Pemeriksaan database gagal: {e}")
        message = str(e).lower()
        return next((hint for part, hint in DATABASE_HINTS if part in message),
                    "Database tidak dapat dihubungi. Lihat Logs di Vercel.")
    if missing:
        return f"Tabel belum ada: {', '.join(missing)}. Jalankan migrations/schema_postgres.sql di Supabase."
    return "ok"


def _check_auth() -> str:
    url = f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/.well-known/jwks.json"
    try:
        res = httpx.get(url, headers={"apikey": settings.SUPABASE_ANON_KEY}, timeout=CHECK_TIMEOUT_SECONDS)
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        logger.error(f"Pemeriksaan Supabase Auth gagal: {e}")
        return "Supabase Auth tidak dapat dihubungi. Periksa SUPABASE_URL."
    return "ok" if res.status_code == 200 else f"JWKS Supabase merespons HTTP {res.status_code}. Periksa SUPABASE_URL."


def run_checks() -> Dict[str, Union[str, List[str]]]:
    """Memeriksa tiap layanan pendukung. Hasil tidak memuat rahasia sehingga aman ditampilkan."""
    return {
        "config": find_config_problems(os.environ) or "ok",
        "database": _check_database(),
        "auth": _check_auth() if settings.SUPABASE_URL else "SUPABASE_URL belum diisi.",
        "storage": storage.check_bucket() if storage.uses_supabase_storage() else "ok",
    }
