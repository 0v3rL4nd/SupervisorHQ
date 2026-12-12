"""Shared FastAPI runtime dependencies: lazy LangGraph singleton, rate limiting, and semantic firewall."""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

from fastapi import HTTPException, Request

from src.core import security as sec_guard
from src.core.config import BASE_DIR, DOCS_DIR
from src.workflow.graph import compila_grafo_ufficio

logger = logging.getLogger(__name__)

API_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(API_DIR, "static")

os.makedirs(DOCS_DIR, exist_ok=True)
if not os.path.isdir(STATIC_DIR):
    raise RuntimeError(f"Cartella static non trovata in: {STATIC_DIR}")

CACHE_EMAIL_PER_UTENTE: dict[str, list] = {}

_OFFICE_GRAPH: Any = None
_OFFICE_GRAPH_LOCK = threading.Lock()


def get_office_graph():
    """Return the compiled LangGraph office workflow, initializing it lazily on first access."""
    global _OFFICE_GRAPH
    if _OFFICE_GRAPH is not None:
        return _OFFICE_GRAPH
    with _OFFICE_GRAPH_LOCK:
        if _OFFICE_GRAPH is None:
            logger.info("Compiling LangGraph office workflow...")
            _OFFICE_GRAPH = compila_grafo_ufficio()
            logger.info("LangGraph office workflow ready.")
    return _OFFICE_GRAPH


def ottieni_ip_client(request: Request) -> str:
    """Extract the client IP address (respecting X-Forwarded-For behind reverse proxies)."""
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(
    endpoint: str,
    max_requests: int = 10,
    window_sec: int = 60,
    detail_template: str = "Troppe richieste. Riprova tra {retry} secondi.",
):
    """FastAPI dependency factory enforcing per-IP sliding-window rate limits."""
    def _dependency(request: Request) -> str:
        ip = ottieni_ip_client(request)
        ok, retry = sec_guard.verifica_rate_limit(
            ip,
            endpoint,
            max_richieste=max_requests,
            finestra_sec=window_sec,
        )
        if not ok:
            raise HTTPException(
                status_code=429,
                detail=detail_template.format(retry=retry),
                headers={"Retry-After": str(retry)},
            )
        return ip

    return _dependency


def enforce_semantic_firewall(
    text: str,
    context: str,
    *,
    error_prefix: str = "Richiesta bloccata dal Semantic Firewall",
) -> dict[str, Any]:
    """Run the Semantic Firewall on untrusted text and raise HTTP 403 if blocked."""
    check = sec_guard.analizza_sicurezza_testo(text, contesto=context)
    if not check.get("sicuro", False):
        level = check.get("livello_rischio", "ALTO")
        reason = check.get("motivo", "rischio rilevato")
        raise HTTPException(
            status_code=403,
            detail=f"{error_prefix} ({level}): {reason}",
        )
    return check