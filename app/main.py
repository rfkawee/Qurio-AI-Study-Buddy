import os
import logging
from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.config import settings
from app.core.health import run_checks
from app.database import init_db
from app.routers import documents, chat, summary, quiz, study_tools

# Konfigurasi Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("qurio")

# Inisialisasi Database
if settings.AUTO_INIT_DB:
    init_db()

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Memulai Qurio Backend Server...")
    yield
    logger.info("Mematikan Qurio Backend Server...")

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Backend API untuk platform belajar cerdas Qurio (True RAG + LLM).",
    lifespan=lifespan
)

# CORS Middleware (mengizinkan frontend Vite React di port 5173 atau custom port)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Registrasi Router
app.include_router(documents.router)
app.include_router(chat.router)
app.include_router(summary.router)
app.include_router(quiz.router)
app.include_router(study_tools.router)

@app.exception_handler(OperationalError)
@app.exception_handler(ProgrammingError)
async def database_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error(f"Database gagal pada {request.method} {request.url.path}", exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Database sedang bermasalah. Buka /api/health?check=1 untuk melihat penyebabnya."},
    )


@app.get("/api/health", tags=["Health"])
def health_check(check: bool = False) -> Dict[str, Any]:
    """Status backend. Dengan ?check=1, database, login, dan penyimpanan ikut diperiksa."""
    result: Dict[str, Any] = {
        "status": "healthy",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV
    }
    if check:
        result["checks"] = run_checks()
    return result

# Sajikan Frontend build jika tersedia (production mode)
frontend_dist = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "dist"))
if os.path.exists(frontend_dist):
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
