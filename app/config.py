import os
import re
from typing import Literal, Optional
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

from app.core.diagnostics import clean

# Cari file .env di root
env_path = Path(__file__).resolve().parent.parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()

# Vercel mengisi variabel VERCEL=1. Di sana defaultnya production, tanpa disk tetap.
ON_VERCEL = bool(os.getenv("VERCEL"))

# Variabel yang boleh sengaja dikosongkan
BLANK_ALLOWED = {"EMBEDDING_MODEL"}


def _normalize_env(names: list[str]) -> None:
    """Merapikan nilai hasil salin-tempel: kutip dan spasi dibuang, nilai kosong memakai default."""
    for name in names:
        if name not in os.environ:
            continue
        value = clean(os.environ[name])
        if name == "SUPABASE_URL":
            value = re.sub(r"/(rest|auth|storage)/v1.*$", "", value).rstrip("/")
            if value.endswith(".supabase.co") and "://" not in value:
                value = f"https://{value}"
        if value or name in BLANK_ALLOWED:
            os.environ[name] = value
        else:
            del os.environ[name]
    if ON_VERCEL:
        # Nilai lokal dari .env.example tidak berlaku di Vercel: disk hanya-baca, dan mode
        # development akan membuka akun tamu bersama untuk publik.
        os.environ["APP_ENV"] = "production"
        os.environ["STORAGE_BACKEND"] = "supabase"


_normalize_env([
    "APP_ENV", "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "EMBEDDING_MODEL", "EMBEDDING_ALLOW_TRUNCATION",
    "DATABASE_URL", "AUTO_INIT_DB", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY",
    "MAX_FILE_SIZE_MB", "UPLOAD_DIR", "STORAGE_BACKEND",
])

class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")
    
    APP_NAME: str = "Qurio"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = os.getenv("APP_ENV", "production" if ON_VERCEL else "development")
    
    # OpenRouter API (Primary LLM & Reasoning Engine)
    OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "")
    OPENROUTER_MODEL: str = os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")

    # Model embedding (768 dimensi). Kosongkan untuk memakai pencarian kata kunci saja.
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "openai/text-embedding-3-small")
    # Izinkan memotong vektor yang lebih panjang; hanya untuk model yang mendukung Matryoshka
    EMBEDDING_ALLOW_TRUNCATION: bool = False
    
    # Database URL: default ke SQLite lokal qurio.db jika PostgreSQL belum dikonfigurasi
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./qurio.db")
    # Buat tabel otomatis saat server menyala. Di Vercel skema dibuat sekali lewat migrations/.
    AUTO_INIT_DB: bool = not ON_VERCEL
    
    # Supabase Auth
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", "")
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    
    # File limits (Maksimal 5 MB per file, tanpa batasan halaman)
    MAX_FILE_SIZE_MB: int = int(os.getenv("MAX_FILE_SIZE_MB", "5"))
    MAX_PAGE_COUNT: Optional[int] = None
    UPLOAD_DIR: str = os.getenv("UPLOAD_DIR", "./uploads")
    # 'local' (folder UPLOAD_DIR) atau 'supabase' (Supabase Storage)
    STORAGE_BACKEND: Literal["local", "supabase"] = "supabase" if ON_VERCEL else "local"

settings = Settings()

# Pastikan folder upload ada
if settings.STORAGE_BACKEND == "local":
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
