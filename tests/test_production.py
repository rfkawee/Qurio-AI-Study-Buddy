import json
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.index import app as vercel_app
from app.config import settings
from app.core import openrouter
from app.database import engine, is_postgres
from app.main import app

client = TestClient(app)
HEADERS = {"X-Member-Id": "MBR-PRODUCT1"}


@pytest.fixture
def doc_id() -> str:
    files = {"file": ("bab.txt", b"Bab 1 Mitokondria menghasilkan energi ATP.", "text/plain")}
    return client.post("/api/documents/upload", headers=HEADERS, files=files).json()["id"]


def install_chat(monkeypatch: pytest.MonkeyPatch, create: Any) -> None:
    completions = SimpleNamespace(create=create)
    monkeypatch.setattr(openrouter, "get_openrouter_client", lambda: SimpleNamespace(chat=SimpleNamespace(completions=completions)))


def chat_events(doc_id: str) -> List[Dict[str, Any]]:
    res = client.post("/api/chat", headers=HEADERS, json={"document_id": doc_id, "question": "Apa itu mitokondria?"})
    return [json.loads(line[6:]) for line in res.text.split("\n\n") if line.startswith("data: ")]


def failing(**_: Any) -> Any:
    raise RuntimeError("429 kuota habis")


def token(content: str) -> Any:
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content))])


def test_guest_is_rejected_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/health").status_code == 200


def test_quiz_reports_error_when_ai_fails(monkeypatch: pytest.MonkeyPatch, doc_id: str) -> None:
    install_chat(monkeypatch, failing)
    res = client.post("/api/quiz/generate", headers=HEADERS, json={"document_id": doc_id, "topic": "Bab 1", "num_questions": 1})
    assert res.status_code == 500
    assert "AI" in res.json()["detail"]


def test_failed_summary_is_not_saved(monkeypatch: pytest.MonkeyPatch, doc_id: str) -> None:
    install_chat(monkeypatch, failing)
    assert client.post("/api/summary", headers=HEADERS, json={"document_id": doc_id}).status_code == 500
    assert client.get("/api/summary", headers=HEADERS, params={"document_id": doc_id}).json() is None


def test_chat_sends_error_event_when_ai_fails(monkeypatch: pytest.MonkeyPatch, doc_id: str) -> None:
    install_chat(monkeypatch, failing)
    events = chat_events(doc_id)
    assert len(events) == 1
    assert "AI" in events[0]["error"]


def test_interrupted_chat_is_not_continued_by_another_model(monkeypatch: pytest.MonkeyPatch, doc_id: str) -> None:
    def interrupted(**_: Any) -> Iterator[Any]:
        yield token("Sebagian")
        raise RuntimeError("koneksi putus")

    install_chat(monkeypatch, interrupted)
    events = chat_events(doc_id)
    assert [e.get("token") for e in events if e.get("token")] == ["Sebagian"]
    assert "error" in events[-1]
    history = client.get("/api/chat/history", headers=HEADERS, params={"document_id": doc_id}).json()
    assert [m["role"] for m in history] == ["user"]


def test_sample_answers_are_disabled_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    with pytest.raises(openrouter.AIUnavailableError):
        openrouter.generate_document_summary("Judul", "Isi")


def test_quiz_answer_key_is_never_guessed(monkeypatch: pytest.MonkeyPatch, doc_id: str) -> None:
    options = ["satu", "dua", "tiga", "empat"]
    questions = [
        {"question": "Valid?", "options": options, "correct_answer": "b. dua", "explanation": "e", "relevant_page": 1},
        {"question": "Tanpa kunci?", "options": options, "correct_answer": "?", "explanation": "e", "relevant_page": 1},
        {"question": "Kurang opsi?", "options": options[:2], "correct_answer": "A", "explanation": "e", "relevant_page": 1},
    ]
    message = SimpleNamespace(content=json.dumps({"questions": questions}))
    install_chat(monkeypatch, lambda **_: SimpleNamespace(choices=[SimpleNamespace(message=message)]))
    body = client.post(
        "/api/quiz/generate", headers=HEADERS, json={"document_id": doc_id, "topic": "Bab 1", "num_questions": 3}
    ).json()
    assert [(q["question"], q["correct_answer"]) for q in body["questions"]] == [("Valid?", "B")]
    assert body["total_questions"] == 1


@pytest.mark.parametrize("path", ["/api/health", "/api/index?__path=health"])
def test_vercel_entrypoint_routes_original_and_rewritten_paths(path: str) -> None:
    assert TestClient(vercel_app).get(path).json()["status"] == "healthy"


@pytest.mark.skipif(not is_postgres, reason="RLS hanya ada di PostgreSQL")
def test_row_level_security_is_enabled_on_every_table() -> None:
    with engine.connect() as conn:
        unprotected = conn.execute(text(
            "SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace AND NOT relrowsecurity"
        )).scalars().all()
    assert unprotected == []
