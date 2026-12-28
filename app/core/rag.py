import logging
import math
import re
from typing import Any, Dict, List

from sqlalchemy import text
from sqlalchemy.orm import Session, defer

from app.core.embeddings import embed_texts
from app.database import is_postgres
from app.models.db_models import DocumentChunk

logger = logging.getLogger(__name__)

STOPWORDS = {
    "ada", "adalah", "agar", "akan", "antara", "apa", "apakah", "atau", "bagaimana", "bagi", "bahwa", "berapa",
    "dalam", "dan", "dapat", "dari", "dengan", "ini", "itu", "jelaskan", "kapan", "karena", "mana", "mengapa",
    "oleh", "pada", "saja", "sebutkan", "siapa", "tentang", "untuk", "yaitu", "yang",
    "and", "are", "does", "for", "how", "the", "what", "when", "which", "who", "why", "with",
}


def cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    """Menghitung kemiripan kosinus antara dua vektor."""
    norm = math.hypot(*vec1) * math.hypot(*vec2)
    return sum(a * b for a, b in zip(vec1, vec2)) / norm if norm else 0.0


def _to_result(chunk: DocumentChunk, score: float) -> Dict[str, Any]:
    return {
        "id": chunk.id,
        "chunk_index": chunk.chunk_index,
        "page_number": chunk.page_number,
        "content": chunk.content,
        "score": round(score, 4),
    }


def _rank_by_keywords(chunks: List[DocumentChunk], query: str) -> List[Dict[str, Any]]:
    """Mengurutkan chunk menurut kata query yang dikandungnya; kata yang jarang muncul berbobot lebih besar."""
    words = {w for w in re.findall(r"\w{3,}", query.lower()) if w not in STOPWORDS}
    contents = [c.content.lower() for c in chunks]
    weights = {}
    for word in words:
        # Pencocokan substring agar bentuk berimbuhan ikut ditemukan (fungsi -> berfungsi)
        matches = sum(word in content for content in contents)
        if matches:
            weights[word] = math.log(1 + len(chunks) / matches)

    scored = [
        _to_result(chunk, sum(w * (1 + math.log(content.count(word))) for word, w in weights.items() if word in content))
        for chunk, content in zip(chunks, contents)
    ]
    return sorted(scored, key=lambda r: (-r["score"], r["chunk_index"]))


def _search_pgvector(db: Session, document_id: str, vector: List[float], top_k: int) -> List[Dict[str, Any]]:
    # MATERIALIZED memaksa pencarian eksak di dalam satu dokumen. Indeks HNSW menyaring document_id
    # setelah mencari di seluruh tabel, sehingga hasil dokumen ini bisa kurang atau kosong.
    rows = db.execute(text("""
        WITH doc AS MATERIALIZED (
            SELECT id, chunk_index, page_number, content, embedding
            FROM document_chunks
            WHERE document_id = :doc_id AND embedding IS NOT NULL
        )
        SELECT id, chunk_index, page_number, content, embedding <=> CAST(:qv AS vector) AS distance
        FROM doc ORDER BY distance ASC LIMIT :top_k
    """), {"doc_id": document_id, "qv": str(vector), "top_k": top_k}).all()
    return [
        {"id": r.id, "chunk_index": r.chunk_index, "page_number": r.page_number,
         "content": r.content, "score": round(1.0 - float(r.distance), 4)}
        for r in rows
    ]


def retrieve_relevant_chunks(
    db: Session,
    document_id: str,
    query: str,
    top_k: int = 4
) -> List[Dict[str, Any]]:
    """
    Mengambil top-k potongan dokumen paling relevan: pencarian vektor jika embedding tersedia,
    selain itu pencocokan kata kunci.
    """
    document_chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id)
    if document_chunks.filter(DocumentChunk.embedding.isnot(None)).first():
        vectors = embed_texts([query])
        if vectors and is_postgres:
            return _search_pgvector(db, document_id, vectors[0], top_k)
        if vectors:
            scored = [_to_result(c, cosine_similarity(vectors[0], c.embedding)) for c in document_chunks if c.embedding]
            return sorted(scored, key=lambda r: r["score"], reverse=True)[:top_k]

    chunks = document_chunks.options(defer(DocumentChunk.embedding)).order_by(DocumentChunk.chunk_index.asc()).all()
    return _rank_by_keywords(chunks, query)[:top_k]
