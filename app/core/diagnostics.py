"""
Pemeriksaan variabel lingkungan untuk deploy Vercel + Supabase.

Modul ini sengaja tidak mengimpor app.config atau app.database, karena juga dipakai untuk
menjelaskan kegagalan saat keduanya tidak dapat dimuat. Pesan tidak pernah memuat isi variabel.
"""
from typing import List, Mapping, Optional
from urllib.parse import urlsplit

import jwt
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

REQUIRED = ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "OPENROUTER_API_KEY")
PLACEHOLDERS = ("your-", "your_", "...")
POOLER_HINT = "Salin alamat Transaction pooler (port 6543) dari tombol Connect di Supabase."


def clean(value: str) -> str:
    """Membuang spasi dan tanda kutip yang ikut tersalin."""
    return value.strip().strip("\"'").strip()


def _project_ref(supabase_url: str) -> Optional[str]:
    host = urlsplit(supabase_url if "://" in supabase_url else f"https://{supabase_url}").hostname or ""
    return host.removesuffix(".supabase.co") if host.endswith(".supabase.co") else None


def _database_problem(value: str, ref: Optional[str]) -> Optional[str]:
    if "[YOUR-PASSWORD]" in value:
        return "DATABASE_URL masih berisi [YOUR-PASSWORD]. Ganti dengan kata sandi database Anda."
    if not value.startswith(("postgres://", "postgresql://")):
        return f"DATABASE_URL harus diawali postgresql://. {POOLER_HINT}"
    try:
        url = make_url(value.replace("postgres://", "postgresql://", 1))
    except (ArgumentError, ValueError):
        return f"DATABASE_URL salah format. {POOLER_HINT}"

    host, user, password = url.host or "", url.username or "", str(url.password or "")
    if "@" in host:
        return ("DATABASE_URL: kata sandi mengandung simbol @. Ganti kata sandi database dengan huruf dan angka saja, "
                "atau tulis @ sebagai %40.")
    if password.startswith("[") and password.endswith("]"):
        return "DATABASE_URL: hapus kurung siku [ ] di sekitar kata sandi."
    if host.startswith("db.") and host.endswith(".supabase.co"):
        return f"DATABASE_URL memakai Direct connection yang tidak dapat dijangkau dari Vercel. {POOLER_HINT}"
    if host.endswith(".pooler.supabase.com"):
        if "." not in user:
            return f"DATABASE_URL: nama pengguna harus berbentuk postgres.<id-proyek>. {POOLER_HINT}"
        if ref and user.split(".", 1)[1] != ref:
            return "DATABASE_URL berasal dari proyek Supabase yang berbeda dengan SUPABASE_URL."
    return None


def _supabase_url_problem(value: str) -> Optional[str]:
    host = urlsplit(value if "://" in value else f"https://{value}").hostname or ""
    if "." not in host and host != "localhost" or host in ("supabase.com", "www.supabase.com"):
        return "SUPABASE_URL harus berbentuk https://<id-proyek>.supabase.co."
    return None


def _key_problem(name: str, value: str, role: str, new_prefix: str, ref: Optional[str]) -> Optional[str]:
    if value.startswith("sb_"):
        return None if value.startswith(new_prefix) else f"{name} harus berisi kunci {role} ({new_prefix}...)."
    try:
        claims = jwt.decode(value, options={"verify_signature": False})
    except jwt.PyJWTError:
        return f"{name} bukan kunci Supabase yang utuh. Salin ulang kunci {role}."
    if claims.get("role") != role:
        return f"{name} harus berisi kunci {role}, bukan jenis kunci lain."
    if ref and claims.get("ref") not in (None, ref):
        return f"{name} berasal dari proyek Supabase yang berbeda dengan SUPABASE_URL."
    return None


def find_config_problems(env: Mapping[str, str]) -> List[str]:
    """Daftar masalah konfigurasi; kosong jika tidak ada yang mencurigakan."""
    values = {name: clean(env.get(name, "")) for name in REQUIRED}
    problems: List[str] = []
    usable: List[str] = []
    for name, value in values.items():
        if not value:
            problems.append(f"{name} belum diisi.")
        elif any(marker in value for marker in PLACEHOLDERS):
            problems.append(f"{name} masih berisi nilai contoh.")
        else:
            usable.append(name)

    ref = _project_ref(values["SUPABASE_URL"]) if "SUPABASE_URL" in usable else None
    checks = {
        "DATABASE_URL": lambda v: _database_problem(v, ref),
        "SUPABASE_URL": _supabase_url_problem,
        "SUPABASE_ANON_KEY": lambda v: _key_problem("SUPABASE_ANON_KEY", v, "anon", "sb_publishable_", ref),
        "SUPABASE_SERVICE_ROLE_KEY": lambda v: _key_problem(
            "SUPABASE_SERVICE_ROLE_KEY", v, "service_role", "sb_secret_", ref),
    }
    for name in usable:
        problem = checks[name](values[name]) if name in checks else None
        if problem:
            problems.append(problem)
    return problems
