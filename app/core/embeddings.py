import logging
import math
from typing import List, Optional

from app.config import settings
from app.core.openrouter import get_openrouter_client

logger = logging.getLogger(__name__)

EMBEDDING_DIMENSIONS = 768
BATCH_SIZE = 64


def _fit_dimensions(vector: List[float]) -> List[float]:
    """Memastikan vektor 768 dimensi. Pemotongan hanya sah untuk model Matryoshka, jadi harus diizinkan eksplisit."""
    if len(vector) == EMBEDDING_DIMENSIONS:
        return vector
    if len(vector) < EMBEDDING_DIMENSIONS or not settings.EMBEDDING_ALLOW_TRUNCATION:
        raise ValueError(f"model menghasilkan {len(vector)} dimensi, dibutuhkan {EMBEDDING_DIMENSIONS}")
    truncated = vector[:EMBEDDING_DIMENSIONS]
    norm = math.hypot(*truncated)
    if norm == 0:
        raise ValueError("vektor nol setelah dipotong")
    return [v / norm for v in truncated]


def embed_texts(texts: List[str]) -> Optional[List[List[float]]]:
    """
    Menghitung embedding per kelompok. Mengembalikan None jika tidak tersedia;
    pemanggil lalu memakai pencarian kata kunci, bukan vektor tiruan.
    """
    client = get_openrouter_client() if settings.EMBEDDING_MODEL and texts else None
    if not client:
        return None
    try:
        vectors: List[List[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start:start + BATCH_SIZE]
            res = client.embeddings.create(
                model=settings.EMBEDDING_MODEL,
                input=batch,
                dimensions=EMBEDDING_DIMENSIONS,
                encoding_format="float",
            )
            items = sorted(res.data, key=lambda d: d.index)
            if len(items) != len(batch):
                raise ValueError(f"{len(items)} embedding untuk {len(batch)} teks")
            vectors.extend(_fit_dimensions(item.embedding) for item in items)
        return vectors
    except Exception as e:
        logger.warning(f"Embedding {settings.EMBEDDING_MODEL} tidak tersedia, memakai kata kunci: {e}")
        return None
