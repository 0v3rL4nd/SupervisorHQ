from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from src.core.database import registra_evento_sicurezza

_LOCK = threading.Lock()
_REQUEST_LOG: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def reset_rate_limit() -> None:
    """Azzera i contatori sliding-window del rate limiter."""
    with _LOCK:
        _REQUEST_LOG.clear()


def verifica_rate_limit(
    ip: str,
    endpoint: str,
    max_richieste: int = 5,
    finestra_sec: int = 60,
) -> tuple[bool, int]:
    """
    Rate limiter sliding-window in-memory per coppia (IP, endpoint).
    Restituisce (consentito, secondi_attesa_se_bloccato).
    """
    chiave = ((ip or "unknown").strip(), endpoint.strip())
    ora = time.monotonic()
    soglia_inizio = ora - finestra_sec

    with _LOCK:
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