import os
import subprocess
import sys
from typing import Dict

import jwt
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.diagnostics import find_config_problems
from app.main import app
from tests.test_storage_flow import FakeStorage, storage  # noqa: F401 (fixture)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def key(role: str, ref: str = "abcd") -> str:
    return jwt.encode({"role": role, "ref": ref}, "x" * 32, algorithm="HS256")


GOOD: Dict[str, str] = {
    "DATABASE_URL": "postgresql://postgres.abcd:rahasia@aws-0-ap-southeast-1.pooler.supabase.com:6543/postgres",
    "SUPABASE_URL": "https://abcd.supabase.co",
    "SUPABASE_ANON_KEY": key("anon"),
    "SUPABASE_SERVICE_ROLE_KEY": key("service_role"),
    "OPENROUTER_API_KEY": "sk-or-v1-x",
}


def test_correct_configuration_has_no_problems() -> None:
    assert find_config_problems(GOOD) == []


def test_new_style_supabase_keys_are_accepted() -> None:
    keys = {"SUPABASE_ANON_KEY": "sb_publishable_x", "SUPABASE_SERVICE_ROLE_KEY": "sb_secret_x"}
    assert find_config_problems({**GOOD, **keys}) == []


@pytest.mark.parametrize("name,value,hint", [
    ("DATABASE_URL", "", "belum diisi"),
    ("DATABASE_URL", "sqlite:///./qurio.db", "Transaction pooler"),
    ("DATABASE_URL", "postgresql://postgres.abcd:[YOUR-PASSWORD]@h.pooler.supabase.com:6543/postgres", "[YOUR-PASSWORD]"),
    ("DATABASE_URL", "postgresql://postgres.abcd:pa@ss@h.pooler.supabase.com:6543/postgres", "simbol"),
    ("DATABASE_URL", "postgresql://postgres.abcd:[rahasia]@h.pooler.supabase.com:6543/postgres", "kurung siku"),
    ("DATABASE_URL", "postgresql://postgres:rahasia@h.pooler.supabase.com:6543/postgres", "nama pengguna"),
    ("DATABASE_URL", "postgresql://postgres:rahasia@db.abcd.supabase.co:5432/postgres", "Transaction pooler"),
    ("DATABASE_URL", "postgresql://postgres.lain:rahasia@h.pooler.supabase.com:6543/postgres", "proyek"),
    ("SUPABASE_URL", "https://your-project-id.supabase.co", "contoh"),
    ("SUPABASE_URL", "https://supabase.com/dashboard/project/abcd", "https://"),
    ("SUPABASE_SERVICE_ROLE_KEY", key("anon"), "service_role"),
    ("SUPABASE_SERVICE_ROLE_KEY", "sb_publishable_x", "service_role"),
    ("SUPABASE_SERVICE_ROLE_KEY", key("service_role", "lain"), "proyek"),
    ("SUPABASE_ANON_KEY", key("service_role"), "anon"),
])
def test_configuration_mistake_is_named_without_leaking_values(name: str, value: str, hint: str) -> None:
    problems = find_config_problems({**GOOD, name: value})
    assert len(problems) == 1
    assert name in problems[0] and hint in problems[0]
    assert "rahasia" not in problems[0] and "eyJ" not in problems[0]


def run_on_vercel(env: Dict[str, str], code: str) -> str:
    """Menyalakan titik masuk Vercel di proses baru, karena konfigurasi dibaca saat import."""
    result = subprocess.run(
        [sys.executable, "-c", "from fastapi.testclient import TestClient\nfrom api.index import app\nc = TestClient(app)\n" + code],
        cwd=ROOT, env={"PATH": os.environ["PATH"], "VERCEL": "1", **env}, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_server_that_cannot_start_explains_why() -> None:
    out = run_on_vercel(
        {**GOOD, "DATABASE_URL": "bukan alamat"},
        "for p in ('/api/health', '/api/index?__path=documents'):\n    r = c.get(p); print(r.status_code, r.json()['detail'])",
    )
    lines = out.strip().splitlines()
    assert all(line.startswith("500 ") and "DATABASE_URL" in line for line in lines)
    assert len(lines) == 2


def test_example_env_values_do_not_break_or_unlock_vercel() -> None:
    env = {**GOOD, "DATABASE_URL": f"\"{GOOD['DATABASE_URL']}\" ", "SUPABASE_URL": "https://abcd.supabase.co/rest/v1/",
           "APP_ENV": "development", "STORAGE_BACKEND": "local", "MAX_FILE_SIZE_MB": "", "EMBEDDING_ALLOW_TRUNCATION": "",
           "EMBEDDING_MODEL": ""}
    out = run_on_vercel(env, (
        "from app.config import settings as s\n"
        "print(c.get('/api/health').json()['environment'], c.get('/api/documents').status_code, "
        "s.STORAGE_BACKEND, s.MAX_FILE_SIZE_MB, s.SUPABASE_URL, repr(s.EMBEDDING_MODEL))"
    ))
    assert out.strip() == "production 401 supabase 5 https://abcd.supabase.co ''"


def test_health_check_reports_each_service(storage: FakeStorage) -> None:  # noqa: F811
    checks = TestClient(app).get("/api/health", params={"check": 1}).json()["checks"]
    assert checks["database"] == "ok"
    assert checks["storage"] == "ok"
    assert "JWKS" in checks["auth"]


def test_health_check_reports_wrong_storage_key(monkeypatch: pytest.MonkeyPatch, storage: FakeStorage) -> None:  # noqa: F811
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "salah")
    checks = TestClient(app).get("/api/health", params={"check": 1}).json()["checks"]
    assert "SUPABASE_SERVICE_ROLE_KEY" in checks["storage"]


def test_plain_health_check_does_not_contact_services() -> None:
    assert "checks" not in TestClient(app).get("/api/health").json()


def test_database_failure_tells_owner_where_to_look(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import OperationalError

    from app.database import get_db

    def broken() -> None:
        raise OperationalError("select", {}, Exception("rahasia"))

    monkeypatch.setitem(app.dependency_overrides, get_db, broken)
    res = TestClient(app).get("/api/documents")
    assert res.status_code == 500
    assert "/api/health?check=1" in res.json()["detail"] and "rahasia" not in res.text


def test_missing_table_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import create_engine

    from app.core import health

    monkeypatch.setattr(health, "engine", create_engine("sqlite://"))
    assert "schema_postgres.sql" in TestClient(app).get("/api/health?check=1").json()["checks"]["database"]
