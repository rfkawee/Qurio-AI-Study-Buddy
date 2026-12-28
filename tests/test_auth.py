import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, Iterator, Optional

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)

KID = "test-key"
HS_SECRET = "legacy-secret-with-at-least-32-bytes!!"


class FakeSupabase:
    """Server HTTP lokal yang meniru endpoint JWKS dan /user milik Supabase Auth."""

    def __init__(self) -> None:
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(self.private_key.public_key()))
        jwks = {"keys": [{**jwk, "kid": KID, "alg": "ES256", "use": "sig"}]}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path == "/auth/v1/.well-known/jwks.json":
                    self._reply(200, jwks)
                    return
                if self.path == "/auth/v1/user" and self.headers.get("apikey") == "anon":
                    token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                    try:
                        claims = jwt.decode(token, HS_SECRET, algorithms=["HS256"], audience="authenticated")
                        self._reply(200, {"id": claims["sub"]})
                    except jwt.PyJWTError:
                        self._reply(403, {"msg": "invalid JWT"})
                    return
                self._reply(404, {})

            def _reply(self, status: int, body: Dict[str, Any]) -> None:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args: Any) -> None:
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def token(self, uid: str, key: Optional[Any] = None, alg: str = "ES256", **claims: Any) -> str:
        payload = {"sub": uid, "aud": "authenticated", "exp": int(time.time()) + 600, **claims}
        return jwt.encode(payload, key or self.private_key, algorithm=alg, headers={"kid": KID})


@pytest.fixture
def supabase(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSupabase]:
    fake = FakeSupabase()
    monkeypatch.setattr(settings, "SUPABASE_URL", fake.url)
    monkeypatch.setattr(settings, "SUPABASE_ANON_KEY", "anon")
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def bearer(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def expected_member_id(uid: str) -> str:
    return f"MBR-{uid.replace('-', '')[:8].upper()}"


def test_valid_token_maps_to_member_id_from_supabase_uid(supabase: FakeSupabase) -> None:
    uid = str(uuid.uuid4())
    res = client.get("/api/user/profile", headers=bearer(supabase.token(uid)))
    assert res.status_code == 200
    assert res.json()["id"] == expected_member_id(uid)


def test_member_header_cannot_override_token_identity(supabase: FakeSupabase) -> None:
    uid = str(uuid.uuid4())
    headers = {**bearer(supabase.token(uid)), "X-Member-Id": "MBR-VICTIM01"}
    assert client.get("/api/user/profile", headers=headers).json()["id"] == expected_member_id(uid)


def test_member_header_without_token_is_rejected_when_supabase_configured(supabase: FakeSupabase) -> None:
    assert client.get("/api/documents", headers={"X-Member-Id": "MBR-VICTIM01"}).status_code == 401


def test_token_signed_by_other_key_is_rejected(supabase: FakeSupabase) -> None:
    forged = supabase.token(str(uuid.uuid4()), key=ec.generate_private_key(ec.SECP256R1()))
    assert client.get("/api/documents", headers=bearer(forged)).status_code == 401


def test_expired_token_is_rejected(supabase: FakeSupabase) -> None:
    expired = supabase.token(str(uuid.uuid4()), exp=int(time.time()) - 60)
    assert client.get("/api/documents", headers=bearer(expired)).status_code == 401


def test_token_for_other_audience_is_rejected(supabase: FakeSupabase) -> None:
    token = supabase.token(str(uuid.uuid4()), aud="other")
    assert client.get("/api/documents", headers=bearer(token)).status_code == 401


def test_malformed_token_is_rejected(supabase: FakeSupabase) -> None:
    assert client.get("/api/documents", headers=bearer("bukan-jwt")).status_code == 401


def test_legacy_hs256_token_is_verified_by_supabase(supabase: FakeSupabase) -> None:
    uid = str(uuid.uuid4())
    valid = supabase.token(uid, key=HS_SECRET, alg="HS256")
    res = client.get("/api/user/profile", headers=bearer(valid))
    assert res.status_code == 200
    assert res.json()["id"] == expected_member_id(uid)


def test_forged_legacy_hs256_token_is_rejected(supabase: FakeSupabase) -> None:
    forged = supabase.token(str(uuid.uuid4()), key="x" * 40, alg="HS256")
    assert client.get("/api/documents", headers=bearer(forged)).status_code == 401


def test_unreachable_supabase_is_server_error_not_guest_access(monkeypatch: pytest.MonkeyPatch, supabase: FakeSupabase) -> None:
    monkeypatch.setattr(settings, "SUPABASE_URL", "http://127.0.0.1:1")
    token = supabase.token(str(uuid.uuid4()))
    assert client.get("/api/documents", headers=bearer(token)).status_code == 500


def test_request_without_credentials_is_guest(supabase: FakeSupabase) -> None:
    assert client.get("/api/user/profile").json()["id"] == "MBR-GUEST"


def test_member_header_is_rejected_in_production_without_supabase(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert client.get("/api/documents", headers={"X-Member-Id": "MBR-VICTIM01"}).status_code == 401


def test_bearer_token_is_rejected_when_supabase_not_configured() -> None:
    assert client.get("/api/documents", headers=bearer("VICTIM01-token")).status_code == 401
