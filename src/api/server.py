"""FastAPI application entrypoint with lifespan lifecycle, idempotency, security headers, and global handlers."""

from __future__ import annotations

from contextlib import asynccontextmanager
import hashlib
import json

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from src.api.deps import CACHE_EMAIL_PER_UTENTE, STATIC_DIR, get_office_graph
from src.api.routers import (
    auth,
    catalog_billing,
    chat_collab,
    config_as_code,
    crm,
    documents,
    inbox,
    jobs,
    minutes,
    policy,
    public_portal,
    security_soc,
    tickets,
    users,
)
from src.core.config import ACCESS_COOKIE_NAME
from src.core.db import inizializza_database
from src.core.idempotency import leggi_risposta_idempotente, salva_risposta_idempotente
from src.core.job_queue import stop_worker_job
from src.core.policy_engine import sincronizza_policy_matrix_db
from src.core.security import get_current_username


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite schema, policy matrix, and LangGraph on startup; stop job worker on shutdown."""
    inizializza_database()
    sincronizza_policy_matrix_db()
    get_office_graph()
    try:
        yield
    finally:
        stop_worker_job()


app = FastAPI(
    title="SupervisorHQ API",
    description="Microservizio multi-agente per l'automazione dell'ufficio.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.exception_handler(PermissionError)
async def handle_permission_error(_request: Request, exc: PermissionError):
    """Map unhandled domain PermissionError exceptions consistently to HTTP 403 Forbidden."""
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.middleware("http")
async def gestisci_idempotency_key(request: Request, call_next):
    """Prevent duplicate mutations on POST/PUT requests carrying an `Idempotency-Key` header."""
    idem_key = (request.headers.get("Idempotency-Key") or "").strip()
    if not idem_key or request.method not in {"POST", "PUT"}:
        return await call_next(request)

    auth_identity = request.headers.get("Authorization") or request.cookies.get(ACCESS_COOKIE_NAME) or "anon"
    auth_hash = hashlib.sha256(auth_identity.encode("utf-8")).hexdigest()[:16]
    endpoint_sig = f"{request.method}:{request.url.path}:{auth_hash}"

    cached = leggi_risposta_idempotente(idem_key, endpoint_sig)
    if cached is not None:
        status_code, body = cached
        return JSONResponse(
            status_code=status_code,
            content=body,
            headers={"X-Idempotent-Replay": "true"},
        )

    response = await call_next(request)
    if 200 <= response.status_code < 300 and "application/json" in (response.headers.get("content-type") or ""):
        body_bytes = b"".join([chunk async for chunk in response.body_iterator])
        try:
            parsed = json.loads(body_bytes.decode("utf-8"))
            salva_risposta_idempotente(idem_key, endpoint_sig, response.status_code, parsed)
        except Exception:
            pass
        return Response(
            content=body_bytes,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=response.media_type,
        )

    return response


@app.middleware("http")
async def aggiungi_security_headers(request: Request, call_next):
    """Attach hardened OWASP HTTP security headers to all responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none';"
    )
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "no-cache, must-revalidate")
    return response


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Domain-scoped API routers
app.include_router(public_portal.router)
app.include_router(auth.router)
app.include_router(catalog_billing.router)
app.include_router(tickets.router)
app.include_router(inbox.router)
app.include_router(chat_collab.router)
app.include_router(crm.router)
app.include_router(minutes.router)
app.include_router(documents.router)
app.include_router(users.router)
app.include_router(policy.router)
app.include_router(config_as_code.router)
app.include_router(security_soc.router)
app.include_router(jobs.router)

__all__ = ["app", "CACHE_EMAIL_PER_UTENTE", "get_current_username"]