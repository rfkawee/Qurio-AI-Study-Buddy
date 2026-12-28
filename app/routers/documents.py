import json
import logging
import os
import tempfile
import uuid
from typing import Iterator

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.core import storage
from app.core.auth import get_current_member_id
from app.core.document_parser import parse_and_validate_document
from app.core.ingestion import index_document
from app.core.ownership import get_owned_document
from app.core.youtube_parser import (
    extract_youtube_video_id, fetch_youtube_metadata, process_youtube_reference
)
from app.database import get_db
from app.models.db_models import Document, DocumentChunk
from app.models.schemas import (
    DocumentContentResponse, DocumentListResponse, DocumentPageContent, DocumentResponse,
    ProcessUploadRequest, UploadUrlRequest, UploadUrlResponse, YouTubeReferenceRequest
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["Documents"])

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
}


def _supported_extension(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    if ext not in MEDIA_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Format berkas '{ext}' tidak didukung. Format yang diterima: PDF, Word (.docx), PowerPoint (.pptx), dan Catatan (.txt, .md)"
        )
    return ext


def _index_file(
    db: Session, *, document_id: str, member_id: str, filename: str, local_path: str, stored_path: str
) -> Document:
    """Mengekstrak berkas di local_path lalu menyimpannya dengan rujukan stored_path."""
    try:
        pages, topics, file_size_bytes, page_count, source_type = parse_and_validate_document(local_path, filename)
        return index_document(
            db,
            document_id=document_id,
            member_id=member_id,
            filename=filename,
            file_path=stored_path,
            file_size_bytes=file_size_bytes,
            page_count=page_count,
            source_type=source_type,
            topics=topics,
            pages=pages,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Gagal memproses dokumen.")
        raise HTTPException(status_code=500, detail="Kesalahan sistem saat memproses berkas.") from e


@router.post("/upload", response_model=DocumentResponse)
def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
) -> Document:
    """Unggah langsung ke folder lokal server (maks 5 MB). Dengan Supabase Storage gunakan /upload-url."""
    if storage.uses_supabase_storage():
        raise HTTPException(status_code=400, detail="Server ini menerima berkas lewat /api/documents/upload-url.")

    filename = file.filename or ""
    document_id = str(uuid.uuid4())
    file_path = os.path.join(settings.UPLOAD_DIR, f"{document_id}{_supported_extension(filename)}")
    try:
        with open(file_path, "wb") as f:
            f.write(file.file.read())
        return _index_file(
            db, document_id=document_id, member_id=member_id, filename=filename,
            local_path=file_path, stored_path=file_path
        )
    except Exception:
        if os.path.exists(file_path):
            os.remove(file_path)
        raise


@router.post("/upload-url", response_model=UploadUrlResponse)
def create_upload_url(
    req: UploadUrlRequest,
    member_id: str = Depends(get_current_member_id)
) -> UploadUrlResponse:
    """Izin unggah langsung dari browser ke Supabase Storage, dilanjutkan dengan /process."""
    ext = _supported_extension(req.filename)
    if req.file_size_bytes > storage.max_file_bytes():
        raise storage.file_too_large()

    document_id = str(uuid.uuid4())
    if not storage.uses_supabase_storage():
        return UploadUrlResponse(document_id=document_id)
    path = storage.object_path(member_id, document_id, ext)
    return UploadUrlResponse(document_id=document_id, path=path, token=storage.create_upload_token(path))


@router.post("/process", response_model=DocumentResponse)
def process_uploaded_document(
    req: ProcessUploadRequest,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
) -> Document:
    """Mengekstrak dan mengindeks berkas yang sudah diunggah browser ke Supabase Storage."""
    if not storage.uses_supabase_storage():
        raise HTTPException(status_code=400, detail="Server ini memakai penyimpanan lokal.")

    document_id = str(req.document_id)
    ext = _supported_extension(req.filename)
    if db.get(Document, document_id):
        get_owned_document(db, document_id, member_id)
        raise HTTPException(status_code=400, detail="Berkas ini sudah diproses.")

    path = storage.object_path(member_id, document_id, ext)
    try:
        data = storage.download(path)
        if data is None:
            raise HTTPException(status_code=404, detail="Berkas yang diunggah tidak ditemukan.")
        with tempfile.NamedTemporaryFile(suffix=ext) as tmp:
            tmp.write(data)
            tmp.flush()
            return _index_file(
                db, document_id=document_id, member_id=member_id, filename=req.filename,
                local_path=tmp.name, stored_path=path
            )
    except HTTPException as e:
        if e.status_code != 404:
            storage.delete(path)
        raise


@router.post("/youtube", response_model=DocumentResponse)
async def add_youtube_reference(
    req: YouTubeReferenceRequest,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
) -> Document:
    """Menambahkan referensi video YouTube, mengekstrak transkrip teks, dan mengindeks ke RAG."""
    video_id = extract_youtube_video_id(req.url)
    if not video_id:
        raise HTTPException(
            status_code=400,
            detail="Tautan YouTube tidak valid. Mohon periksa kembali link video YouTube yang Anda masukkan."
        )

    metadata = await fetch_youtube_metadata(video_id)

    def ingest() -> Document:
        pages, topics, page_count = process_youtube_reference(video_id, metadata)
        return index_document(
            db,
            document_id=str(uuid.uuid4()),
            member_id=member_id,
            filename=f"[YouTube] {metadata['title']}"[:255],
            file_path=f"https://www.youtube.com/watch?v={video_id}",
            file_size_bytes=0,
            page_count=page_count,
            source_type="youtube",
            topics=topics,
            pages=pages,
        )

    try:
        return await run_in_threadpool(ingest)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Gagal memproses video YouTube.")
        raise HTTPException(status_code=500, detail="Gagal memproses materi YouTube.") from e


@router.get("", response_model=DocumentListResponse)
def list_documents(
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
):
    """Mendapatkan daftar seluruh dokumen yang diunggah khusus untuk member_id aktif."""
    docs = db.query(Document).filter(Document.user_id == member_id).order_by(Document.created_at.desc()).all()
    return {"documents": docs}


@router.get("/{document_id}/content", response_model=DocumentContentResponse)
def get_document_content(
    document_id: str,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
):
    """Mengambil seluruh halaman/slide/transkrip teks untuk penampil Content Reader panel di sisi kiri."""
    doc = db.query(Document).filter(Document.id == document_id, Document.user_id == member_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Materi pembelajaran tidak ditemukan.")

    cache_path = os.path.join(settings.UPLOAD_DIR, f"{document_id}_content.json")
    pages = [DocumentPageContent(**p) for p in doc.content.pages] if doc.content else []

    # Dokumen lokal lama menyimpan isinya di berkas JSON
    if not pages and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                pages_data = json.load(f)
                for p in pages_data:
                    pages.append(DocumentPageContent(
                        page_number=p.get("page_number", 1),
                        text=p.get("text", ""),
                        title=p.get("title"),
                        start_seconds=p.get("start_seconds")
                    ))
        except Exception as e:
            logger.warning(f"Gagal membaca cache konten dokumen: {e}")

    # Fallback: jika cache json belum ada, ambil dari chunks yang tersimpan di DB
    if not pages:
        chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id).order_by(DocumentChunk.chunk_index.asc()).all()
        # Kelompokkan per page_number
        grouped: dict[int, list[str]] = {}
        for c in chunks:
            grouped.setdefault(c.page_number, []).append(c.content)

        for p_num in sorted(grouped.keys()):
            pages.append(DocumentPageContent(
                page_number=p_num,
                text="\n\n".join(grouped[p_num]),
                title=f"Halaman {p_num}"
            ))

    return DocumentContentResponse(
        document_id=doc.id,
        filename=doc.filename,
        source_type=doc.source_type or "pdf",
        pages=pages
    )


@router.get("/{document_id}/file", response_model=None)
def get_document_file(
    document_id: str,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
) -> Response:
    """Streaming file asli untuk ditampilkan pada In-App Viewer."""
    doc = get_owned_document(db, document_id, member_id)
    media_type = MEDIA_TYPES.get(os.path.splitext(doc.filename)[1].lower(), "application/octet-stream")

    if storage.uses_supabase_storage() and doc.source_type != "youtube":
        data = storage.download(doc.file_path)
        if data is not None:
            # Harus streaming: respons biasa di Vercel dibatasi 4,5 MB
            return StreamingResponse(_iter_parts(data), media_type=media_type)
    elif os.path.exists(doc.file_path):
        return FileResponse(
            doc.file_path, media_type=media_type, filename=doc.filename, content_disposition_type="inline"
        )
    raise HTTPException(status_code=404, detail="Berkas tidak ditemukan di server.")


def _iter_parts(data: bytes, size: int = 256 * 1024) -> Iterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start:start + size]


@router.delete("/{document_id}")
def delete_document(
    document_id: str,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
):
    """Menghapus dokumen dan seluruh chunk dari database serta storage lokal khusus pemilik member_id."""
    doc = db.query(Document).filter(Document.id == document_id, Document.user_id == member_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Dokumen tidak ditemukan atau bukan milik Anda.")

    file_path, is_youtube = doc.file_path, doc.source_type == "youtube"
    db.delete(doc)
    db.commit()

    if storage.uses_supabase_storage():
        if not is_youtube:
            storage.delete(file_path)
    else:
        for path in (file_path, os.path.join(settings.UPLOAD_DIR, f"{document_id}_content.json")):
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError as e:
                    logger.warning(f"Gagal menghapus file fisik {path}: {e}")
    return {"message": "Dokumen berhasil dihapus."}
