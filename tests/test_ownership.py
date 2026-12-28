from typing import Any, Dict, Iterator, Optional

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

OWNER = {"X-Member-Id": "MBR-OWNER001"}
INTRUDER = {"X-Member-Id": "MBR-INTRUDER"}
QUESTION = {
    "id": 1, "question": "Q?", "options": ["A. a", "B. b", "C. c", "D. d"],
    "correct_answer": "A", "explanation": "e", "relevant_page": 1,
}


@pytest.fixture
def doc_id() -> Iterator[str]:
    res = client.post(
        "/api/documents/upload",
        headers=OWNER,
        files={"file": ("rahasia.txt", b"Bab 1 Mitokondria menghasilkan energi ATP.", "text/plain")},
    )
    assert res.status_code == 200
    yield res.json()["id"]
    client.delete(f"/api/documents/{res.json()['id']}", headers=OWNER)


CASES = [
    ("GET", "/api/documents/{id}/file", None),
    ("POST", "/api/chat", {"question": "Apa?"}),
    ("POST", "/api/summary", {}),
    ("POST", "/api/quiz/generate", {"topic": "Bab 1", "num_questions": 1}),
    ("POST", "/api/quiz/submit", {"topic": "Bab 1", "answers": [], "questions": [QUESTION]}),
    ("POST", "/api/bookmarks", {"page_number": 1}),
    ("POST", "/api/notes", {"scope": "document", "content": "x"}),
]


def call(method: str, path: str, body: Optional[Dict[str, Any]], doc_id: str, headers: Dict[str, str]) -> int:
    payload = None if body is None else {**body, "document_id": doc_id}
    return client.request(method, path.format(id=doc_id), json=payload, headers=headers).status_code


@pytest.mark.parametrize("method,path,body", CASES, ids=[c[1] for c in CASES])
def test_other_member_cannot_use_document(method: str, path: str, body: Optional[Dict[str, Any]], doc_id: str) -> None:
    assert call(method, path, body, doc_id, INTRUDER) == 404


@pytest.mark.parametrize("method,path,body", CASES, ids=[c[1] for c in CASES])
def test_owner_can_use_document(method: str, path: str, body: Optional[Dict[str, Any]], doc_id: str) -> None:
    assert call(method, path, body, doc_id, OWNER) == 200
