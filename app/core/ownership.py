from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.db_models import Document


def get_owned_document(db: Session, document_id: str, member_id: str) -> Document:
    """Mengambil dokumen milik member_id; HTTP 404 jika tidak ada atau milik pengguna lain."""
    doc = db.query(Document).filter(Document.id == document_id, Document.user_id == member_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan.")
    return doc
