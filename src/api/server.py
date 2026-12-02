from fastapi import FastAPI, Request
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

app = FastAPI(
    title="SupervisorHQ API",
    description="Microservizio multi-agente per l'automazione dell'ufficio.",
    version="1.0.0",
)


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