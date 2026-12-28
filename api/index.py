"""Titik masuk Vercel: mengekspor aplikasi FastAPI Qurio sebagai satu fungsi untuk /api/*."""
import logging
import os
from urllib.parse import parse_qs

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.diagnostics import find_config_problems

logger = logging.getLogger("qurio")


def _startup_error_app(error: Exception) -> FastAPI:
    """Pengganti saat backend gagal menyala, agar penyebabnya terlihat dan bukan 500 kosong."""
    problems = " ".join(find_config_problems(os.environ)) or "Lihat Logs di Vercel."
    detail = f"Backend gagal menyala ({type(error).__name__}). {problems}"
    fallback = FastAPI()

    @fallback.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def explain(path: str) -> JSONResponse:
        return JSONResponse(status_code=500, content={"detail": detail})

    return fallback


def _load_app() -> FastAPI:
    try:
        from app.main import app as qurio
        return qurio
    except Exception as e:
        logger.exception("Backend Qurio gagal menyala")
        return _startup_error_app(e)


app = _load_app()


class RewrittenPathMiddleware:
    """
    vercel.json meneruskan /api/<path> ke /api/index?__path=<path>. Tergantung versi platform,
    aplikasi menerima path asli atau path hasil rewrite; untuk kasus kedua path asli dipulihkan.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].rstrip("/") in ("/api/index", "/api/index.py"):
            original = parse_qs(scope["query_string"].decode("latin-1")).get("__path")
            if original:
                scope = {**scope, "path": f"/api/{original[0]}"}
        await self.app(scope, receive, send)


app.add_middleware(RewrittenPathMiddleware)
