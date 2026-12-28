import json
import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.db_models import DocumentChunk, QuizResult
from app.models.schemas import (
    QuizGenerateRequest, QuizGenerateResponse,
    QuizSubmitRequest, QuizSubmitResponse, QuestionResultDetail,
    QuizHistoryItem
)
from app.core.openrouter import AIUnavailableError, generate_structured_quiz
from app.core.rag import retrieve_relevant_chunks
from app.core.auth import get_current_member_id
from app.core.ownership import get_owned_document

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/quiz", tags=["Quiz"])

@router.post("/generate", response_model=QuizGenerateResponse)
def generate_quiz(
    req: QuizGenerateRequest,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
):
    """Membuat soal kuis pilihan ganda berdasarkan topik dan jumlah soal yang dipilih."""
    doc = get_owned_document(db, req.document_id, member_id)

    # Ambil chunks relevan dengan topik
    search_query = req.topic if req.topic and req.topic != "Semua Bagian Dokumen" else doc.filename
    relevant_chunks = retrieve_relevant_chunks(db, req.document_id, search_query, top_k=15)
    
    if not relevant_chunks:
        # Fallback ke seluruh chunks jika query kosong
        all_chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == req.document_id).limit(15).all()
        relevant_chunks = [{"chunk_index": c.chunk_index, "page_number": c.page_number, "content": c.content} for c in all_chunks]

    if not relevant_chunks:
        raise HTTPException(status_code=400, detail="Materi dokumen tidak cukup untuk membuat kuis.")

    try:
        return generate_structured_quiz(
            topic=req.topic or "Materi Dokumen",
            num_questions=req.num_questions,
            context_chunks=relevant_chunks
        )
    except AIUnavailableError as e:
        logger.error("Pembuatan kuis gagal: seluruh model AI tidak tersedia.")
        raise HTTPException(status_code=500, detail=e.user_message) from e

@router.post("/submit", response_model=QuizSubmitResponse)
def submit_quiz(
    req: QuizSubmitRequest,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
):
    """
    Mengevaluasi seluruh jawaban kuis yang disubmit serentak oleh siswa,
    menghitung skor persentase, dan menyimpan riwayat kuis per member_id.
    """
    get_owned_document(db, req.document_id, member_id)
    user_answer_map = {a.question_id: a.user_answer for a in req.answers}
    
    correct_count = 0
    total = len(req.questions)
    details = []

    for q in req.questions:
        user_ans = user_answer_map.get(q.id)
        clean_user_ans = user_ans.strip()[:1].upper() if user_ans else None
        clean_correct = q.correct_answer.strip()[:1].upper()

        is_correct = (clean_user_ans == clean_correct)
        if is_correct:
            correct_count += 1

        details.append(QuestionResultDetail(
            question_id=q.id,
            question=q.question,
            options=q.options,
            user_answer=clean_user_ans,
            correct_answer=clean_correct,
            is_correct=is_correct,
            explanation=q.explanation,
            relevant_page=q.relevant_page
        ))

    percentage = round((correct_count / total * 100)) if total > 0 else 0

    if percentage >= 80:
        message = "🎉 Pemahaman Luar Biasa! Anda menguasai materi ini dengan sangat baik."
    elif percentage >= 60:
        message = "👍 Hasil yang Bagus! Tinjau kembali beberapa rujukan halaman untuk memperkuat konsep."
    else:
        message = "📚 Perlu Pendalaman Lebih Lanjut. Silakan baca ulang materi melalui viewer di sisi kiri."

    # Simpan riwayat kuis ke DB khusus untuk member_id aktif
    try:
        quiz_record = QuizResult(
            document_id=req.document_id,
            user_id=member_id,
            topic=req.topic,
            total_questions=total,
            score=percentage,
            quiz_data=[d.model_dump() for d in details]
        )
        db.add(quiz_record)
        db.commit()
    except Exception as e:
        logger.warning(f"Gagal menyimpan riwayat kuis ke DB: {e}")

    return QuizSubmitResponse(
        topic=req.topic,
        total_questions=total,
        correct_count=correct_count,
        percentage=percentage,
        message=message,
        details=details
    )

@router.get("/history", response_model=list[QuizHistoryItem])
def get_quiz_history(
    document_id: str,
    db: Session = Depends(get_db),
    member_id: str = Depends(get_current_member_id)
):
    """Mendapatkan riwayat nilai kuis dokumen khusus untuk member_id aktif."""
    records = (
        db.query(QuizResult)
        .filter(QuizResult.document_id == document_id, QuizResult.user_id == member_id)
        .order_by(QuizResult.created_at.desc())
        .all()
    )
    return records
