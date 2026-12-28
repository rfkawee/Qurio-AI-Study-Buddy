import io
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, Iterator
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from tests.test_api import create_sample_pdf

client = TestClient(app)
OWNER = {"X-Member-Id": "MBR-STORAGE1"}
OTHER = {"X-Member-Id": "MBR-STORAGE2"}


class FakeStorage:
    """Server HTTP lokal yang meniru REST API Supabase Storage untuk bucket 'documents'."""

    def __init__(self) -> None:
        self.objects: Dict[str, bytes] = {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _authorized(self) -> bool:
                ok = self.headers.get("apikey") == "service" and self.headers.get("Authorization") == "Bearer service"
                if not ok:
                    self._reply(403)
                return ok

            def do_POST(self) -> None:
                prefix = "/storage/v1/object/upload/sign/documents/"
                if self._authorized() and self.path.startswith(prefix):
                    key = self.path[len(prefix):]
                    self._reply(200, f'{{"url":"/object/upload/sign/documents/{key}?token=tok-1"}}'.encode())

            def do_GET(self) -> None:
                if self.path == "/storage/v1/bucket/documents" and self._authorized():
                    self._reply(200, b'{"id":"documents","public":false}')
                elif self.path.startswith("/storage/v1/object/") and self._authorized():
                    data = fake.objects.get(self._key())
                    self._reply(400 if data is None else 200, data or b"{}")
                elif not self.path.startswith("/storage/"):
                    self._reply(404)

            def do_DELETE(self) -> None:
                if self._authorized():
                    fake.objects.pop(self._key(), None)
                    self._reply(200, b"{}")

            def _key(self) -> str:
                return unquote(self.path.removeprefix("/storage/v1/object/documents/"))

            def _reply(self, status: int, body: bytes = b"{}") -> None:
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeStorage]:
    fake = FakeStorage()
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "supabase")
    monkeypatch.setattr(settings, "SUPABASE_URL", fake.url)
    monkeypatch.setattr(settings, "SUPABASE_SERVICE_ROLE_KEY", "service")
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def request_upload(filename: str = "materi.pdf", size: int = 1000) -> Any:
    return client.post("/api/documents/upload-url", headers=OWNER, json={"filename": filename, "file_size_bytes": size})


def process(document_id: str, filename: str = "materi.pdf", headers: Dict[str, str] = OWNER) -> Any:
    return client.post("/api/documents/process", headers=headers, json={"document_id": document_id, "filename": filename})


def test_uploaded_file_is_indexed_served_and_deleted(storage: FakeStorage) -> None:
    pdf = create_sample_pdf(2).getvalue()
    ticket = request_upload().json()
    assert ticket["path"] == f"MBR-STORAGE1/{ticket['document_id']}.pdf"
    assert ticket["token"] == "tok-1"
    storage.objects[ticket["path"]] = pdf

    doc = process(ticket["document_id"], "biologi – sel.pdf")
    assert doc.status_code == 200
    assert doc.json()["page_count"] == 2
    doc_id = doc.json()["id"]

    served = client.get(f"/api/documents/{doc_id}/file", headers=OWNER)
    assert served.status_code == 200
    assert served.content == pdf
    assert served.headers["content-type"] == "application/pdf"
    pages = client.get(f"/api/documents/{doc_id}/content", headers=OWNER).json()["pages"]
    assert [p["page_number"] for p in pages] == [1, 2]
    assert "Mitokondria" in pages[0]["text"]

    assert client.delete(f"/api/documents/{doc_id}", headers=OWNER).status_code == 200
    assert storage.objects == {}


def test_other_member_cannot_process_uploaded_file(storage: FakeStorage) -> None:
    ticket = request_upload().json()
    storage.objects[ticket["path"]] = create_sample_pdf(1).getvalue()
    assert process(ticket["document_id"], headers=OTHER).status_code == 404
    assert ticket["path"] in storage.objects


def test_file_larger_than_declared_is_rejected_and_removed(storage: FakeStorage) -> None:
    ticket = request_upload().json()
    storage.objects[ticket["path"]] = b"0" * (5 * 1024 * 1024 + 1)
    assert process(ticket["document_id"]).status_code == 413
    assert storage.objects == {}


def test_unreadable_file_is_rejected_and_removed(storage: FakeStorage) -> None:
    ticket = request_upload().json()
    storage.objects[ticket["path"]] = b"bukan pdf"
    assert process(ticket["document_id"]).status_code == 400
    assert storage.objects == {}


def test_processing_twice_keeps_first_document(storage: FakeStorage) -> None:
    ticket = request_upload().json()
    storage.objects[ticket["path"]] = create_sample_pdf(1).getvalue()
    assert process(ticket["document_id"]).status_code == 200
    assert process(ticket["document_id"]).status_code == 400
    assert client.get(f"/api/documents/{ticket['document_id']}/file", headers=OWNER).status_code == 200


def test_upload_url_rejects_oversized_file(storage: FakeStorage) -> None:
    assert request_upload(size=5 * 1024 * 1024 + 1).status_code == 413


def test_upload_url_rejects_unsupported_format(storage: FakeStorage) -> None:
    assert request_upload("program.exe").status_code == 400


def test_local_storage_has_no_signed_upload() -> None:
    res = request_upload()
    assert res.status_code == 200
    assert res.json()["token"] is None


def test_non_ascii_filename_can_be_opened_from_local_storage() -> None:
    files = {"file": ("biologi – sel.pdf", create_sample_pdf(1), "application/pdf")}
    doc_id = client.post("/api/documents/upload", headers=OWNER, files=files).json()["id"]
    assert client.get(f"/api/documents/{doc_id}/file", headers=OWNER).status_code == 200


def test_nul_characters_are_removed_before_saving() -> None:
    files = {"file": ("catatan.txt", io.BytesIO(b"Bab 1 Sel\x00 hidup"), "text/plain")}
    res = client.post("/api/documents/upload", headers=OWNER, files=files)
    assert res.status_code == 200
    pages = client.get(f"/api/documents/{res.json()['id']}/content", headers=OWNER).json()["pages"]
    assert pages[0]["text"] == "Bab 1 Sel hidup"


def test_unknown_document_id_is_not_found(storage: FakeStorage) -> None:
    assert process(str(uuid.uuid4())).status_code == 404
