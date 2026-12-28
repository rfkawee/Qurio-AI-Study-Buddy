import uuid
from types import SimpleNamespace
from typing import Any, Callable, List

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core import embeddings
from app.core.rag import retrieve_relevant_chunks
from app.database import SessionLocal
from app.main import app

client = TestClient(app)
HEADERS = {"X-Member-Id": "MBR-SEARCH01"}
PARAGRAPHS = [
    "Fotosintesis berlangsung di kloroplas dan menghasilkan glukosa. " * 10,
    "Mitokondria berfungsi menghasilkan energi ATP melalui respirasi seluler. " * 10,
    "Ribosom menyusun protein dari asam amino di dalam sel. " * 10,
]


def install_embeddings(monkeypatch: pytest.MonkeyPatch, embed: Callable[[str], List[float]]) -> List[List[str]]:
    """Mengganti klien OpenRouter (batas jaringan) dan mencatat isi tiap permintaan."""
    calls: List[List[str]] = []

    def create(**kwargs: Any) -> Any:
        calls.append(list(kwargs["input"]))
        data = [SimpleNamespace(index=i, embedding=embed(t)) for i, t in enumerate(kwargs["input"])]
        return SimpleNamespace(data=list(reversed(data)))

    monkeypatch.setattr(settings, "EMBEDDING_MODEL", "uji/model")
    monkeypatch.setattr(embeddings, "get_openrouter_client", lambda: SimpleNamespace(embeddings=SimpleNamespace(create=create)))
    return calls


def topic_vector(text: str) -> List[float]:
    lower = text.lower()
    axis = 0 if "fotosintesis" in lower else 1 if "mitokondria" in lower or "pembangkit" in lower else 2
    return [1.0 if i == axis else 0.0 for i in range(768)]


def upload() -> str:
    files = {"file": (f"{uuid.uuid4()}.txt", "\n\n".join(PARAGRAPHS).encode(), "text/plain")}
    res = client.post("/api/documents/upload", headers=HEADERS, files=files)
    assert res.status_code == 200
    return res.json()["id"]


def search(doc_id: str, query: str, top_k: int = 1) -> List[str]:
    with SessionLocal() as db:
        return [c["content"] for c in retrieve_relevant_chunks(db, doc_id, query, top_k=top_k)]


def test_vector_search_finds_meaning_without_shared_words(monkeypatch: pytest.MonkeyPatch) -> None:
    install_embeddings(monkeypatch, topic_vector)
    assert "itokondria" in search(upload(), "organel pembangkit tenaga")[0]


def test_vector_search_is_not_limited_by_other_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    install_embeddings(monkeypatch, topic_vector)
    doc_id = upload()
    for _ in range(15):
        upload()
    assert len(search(doc_id, "fotosintesis", top_k=3)) == 3


def test_document_is_embedded_in_one_request(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_embeddings(monkeypatch, topic_vector)
    upload()
    assert len(calls) == 1
    assert len(calls[0]) > 1


def test_keyword_search_is_used_without_embeddings() -> None:
    assert "itokondria" in search(upload(), "Apa fungsi mitokondria?")[0]


def test_wrong_vector_size_falls_back_to_keywords(monkeypatch: pytest.MonkeyPatch) -> None:
    install_embeddings(monkeypatch, lambda _: [1.0] * 2048)
    assert "itokondria" in search(upload(), "Apa fungsi mitokondria?")[0]


def test_long_vector_is_truncated_only_when_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    install_embeddings(monkeypatch, lambda t: topic_vector(t) + [5.0] * 100)
    monkeypatch.setattr(settings, "EMBEDDING_ALLOW_TRUNCATION", True)
    vectors = embeddings.embed_texts(["mitokondria"])
    assert vectors is not None
    assert vectors[0] == topic_vector("mitokondria")
