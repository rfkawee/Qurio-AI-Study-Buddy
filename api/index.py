"""Titik masuk Vercel: mengekspor aplikasi FastAPI Qurio sebagai satu fungsi untuk /api/*."""
from urllib.parse import parse_qs

from starlette.types import ASGIApp, Receive, Scope, Send

from app.main import app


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
