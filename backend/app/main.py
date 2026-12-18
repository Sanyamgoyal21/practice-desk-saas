"""FastAPI application: JSON API under /api, optional SPA serving, optional in-process worker."""
from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from . import db as dbmod
from .api import auth, chat, clients, documents, firms
from .config import get_settings
from .logging_setup import configure_logging

log = logging.getLogger("practice_desk.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    s = get_settings()
    if s.environment != "test":
        from .migrate import upgrade_db

        upgrade_db()
    stop = threading.Event()
    threads: list[threading.Thread] = []
    if s.run_worker_in_api:
        from .worker.runner import worker_loop

        for i in range(max(1, s.worker_concurrency)):
            t = threading.Thread(target=worker_loop, kwargs={"worker_id": f"api-worker-{i}", "stop": stop}, daemon=True)
            t.start()
            threads.append(t)
        log.info("in-process worker started (%d thread(s))", len(threads))
    yield
    stop.set()
    for t in threads:
        t.join(timeout=10)


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Practice Desk API", version="1.0.0", lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in s.cors_origins.split(",") if o.strip()],
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return resp

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # no stack traces or internals to clients
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    for r in (auth.router, firms.router, clients.router, documents.router, chat.router):
        app.include_router(r, prefix="/api")

    @app.get("/api/health", tags=["ops"])
    def health():
        with dbmod.engine.connect() as c:
            c.execute(text("SELECT 1"))
        return {"status": "ok"}

    dist = s.frontend_dist
    if dist and Path(dist).exists():
        dist = Path(dist)
        if (dist / "assets").exists():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse({"detail": "Not found"}, status_code=404)
            f = (dist / full_path).resolve()
            if full_path and f.is_file() and dist.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
