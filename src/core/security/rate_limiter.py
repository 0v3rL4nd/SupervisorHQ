from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from src.core.db.security_repo import registra_evento_sicurezza

_LOCK = threading.Lock()
_REQUEST_LOG: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_PRUNE_THRESHOLD = 512


def reset_rate_limit() -> None:
    """Clear all in-memory sliding-window rate limiter counters."""
    with _LOCK:
        _REQUEST_LOG.clear()


def verifica_rate_limit(
    ip: str,
    endpoint: str,
    max_richieste: int = 5,
    finestra_sec: int = 60,
) -> tuple[bool, int]:
    """
    In-memory sliding-window rate limiter per (IP, endpoint).
    Returns (allowed, retry_after_seconds).
    """
    chiave = ((ip or "unknown").strip(), endpoint.strip())
    ora = time.monotonic()
    soglia_inizio = ora - finestra_sec

    with _LOCK:
        if len(_REQUEST_LOG) > _PRUNE_THRESHOLD:
            expired_keys = [k for k, q in _REQUEST_LOG.items() if not q or q[-1] <= soglia_inizio]
            for k in expired_keys:
                _REQUEST_LOG.pop(k, None)

        coda = _REQUEST_LOG[chiave]
        while coda and coda[0] <= soglia_inizio:
            coda.popleft()

        if len(coda) >= max_richieste:
            retry_after = max(1, int(finestra_sec - (ora - coda[0])) + 1)
            registra_evento_sicurezza(
                modulo="RATE_LIMIT",
                livello_rischio="MEDIO",
                azione="RATE_LIMIT_EXCEEDED",
                dettaglio=f"Superato limite {max_richieste}/{finestra_sec}s su {endpoint}.",
                utente_o_mittente=chiave[0],
                contesto=endpoint,
            )
            return False, retry_after

        coda.append(ora)
        return True, 0