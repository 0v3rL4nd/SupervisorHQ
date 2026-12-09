import hashlib
import json
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from src.api.deps import STATIC_DIR
from src.api.routers import (
    auth,
    catalog_billing,
    inbox_chat,
    minutes_docs,
    public_portal,
    security_admin,
    tickets,
)
from src.core.async_jobs import leggi_risposta_idempotente, salva_risposta_idempotente
from src.core.security import verifica_admin

app = FastAPI(
    title="SupervisorHQ API",
    description="Microservizio multi-agente per l'automazione dell'ufficio.",
    version="1.0.0",
)


@app.middleware("http")
async def gestisci_idempotency_key(request: Request, call_next):
    """Previene duplicazioni su POST/PUT critici quando il client invia `Idempotency-Key`."""
    idem_key = (request.headers.get("Idempotency-Key") or "").strip()
    if not idem_key or request.method not in {"POST", "PUT"}:
        return await call_next(request)

    auth_hash = hashlib.sha256((request.headers.get("Authorization") or "anon").encode("utf-8")).hexdigest()[:16]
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
    """Applica gli HTTP Security Headers standard OWASP a tutte le risposte."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "frame-ancestors 'none';"
    )
    return response


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Registrazione router modulari
app.include_router(public_portal.router)
app.include_router(auth.router)
app.include_router(catalog_billing.router)
app.include_router(tickets.router)
app.include_router(inbox_chat.router)
app.include_router(minutes_docs.router)
app.include_router(security_admin.router)

__all__ = ["app", "verifica_admin"]