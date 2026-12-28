import logging
import uuid
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.core.chunker import process_document_pages
from app.core.embeddings import embed_texts
from app.database import ensure_user_exists
from app.models.db_models import Document, DocumentChunk, DocumentContent

logger = logging.getLogger(__name__)


def _clean(text: str) -> str:
    """Membuang karakter yang ditolak PostgreSQL (NUL dan surrogate tunggal) dari hasil ekstraksi."""
    return text.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")


def index_document(
    db: Session,
    *,
    document_id: str,
    member_id: str,
    filename: str,
    file_path: str,
    file_size_bytes: int,
    page_count: int,
    source_type: str,
    topics: List[str],
    pages: List[Dict[str, Any]],
) -> Document:
    """Menyimpan dokumen, isi per halaman, dan chunk ber-embedding dalam satu transaksi."""
    pages = [{k: _clean(v) if isinstance(v, str) else v for k, v in page.items()} for page in pages]
    chunks = process_document_pages(pages)
    vectors = embed_texts([c["content"] for c in chunks])

    ensure_user_exists(db, member_id)
    try:
        doc = Document(
            id=document_id,
            user_id=member_id,
            filename=_clean(filename),
            file_path=file_path,
            file_size_bytes=file_size_bytes,
            page_count=page_count,
            source_type=source_type,
            topics=[_clean(t) for t in topics],
        )
        doc.content = DocumentContent(pages=pages)
        doc.chunks = [
            DocumentChunk(
                id=str(uuid.uuid4()),
                chunk_index=c["chunk_index"],
                page_number=c["page_number"],
                content=c["content"],
                embedding=vectors[i] if vectors else None,
            )
            for i, c in enumerate(chunks)
        ]
        db.add(doc)
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(doc)
    logger.info(f"Dokumen {document_id} ({source_type}) diindeks: {len(chunks)} chunks, {page_count} halaman.")
    return doc
