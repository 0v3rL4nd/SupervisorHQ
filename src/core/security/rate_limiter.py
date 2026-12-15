"""SQLite-backed multi-worker-safe sliding-window rate limiter with legacy `_REQUEST_LOG` compatibility."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections import deque

from src.core.db import connection as db_conn
from src.core.db.security_repo import registra_evento_sicurezza

_LOCK = threading.Lock()


def _ensure_rate_limit_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rate_limit_hits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ip TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            hit_ts REAL NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rate_limit_key_ts ON rate_limit_hits(ip, endpoint, hit_ts)")


def reset_rate_limit() -> None:
    """Clear all sliding-window rate limiter entries from SQLite (and memory fallback)."""
    with _LOCK:
        _MEMORY_FALLBACK.clear()
        try:
            with db_conn.get_connection() as conn:
                _ensure_rate_limit_table(conn)
                conn.execute("DELETE FROM rate_limit_hits")
                conn.commit()
        except Exception:
            pass


class _PersistentRateLimitCompat(dict):
    """Backward-compatible proxy so legacy tests calling `_REQUEST_LOG.clear()` reset SQLite too."""

    def clear(self) -> None:
        super().clear()
        reset_rate_limit()


_MEMORY_FALLBACK: dict[tuple[str, str], deque[float]] = {}
_REQUEST_LOG = _PersistentRateLimitCompat()


def verifica_rate_limit(
    ip: str,
    endpoint: str,
    max_richieste: int = 5,
    finestra_sec: int = 60,
) -> tuple[bool, int]:
    """
    SQLite-backed sliding-window rate limiter per (IP, endpoint), safe across multiple
    worker processes. Returns `(allowed, retry_after_seconds)`.
    """
    ip_clean = (ip or "unknown").strip()
    ep_clean = endpoint.strip()
    now = time.time()
    window_start = now - finestra_sec

    with _LOCK:
        try:
            with db_conn.get_connection() as conn:
                _ensure_rate_limit_table(conn)
                conn.execute(
                    "DELETE FROM rate_limit_hits WHERE ip = ? AND endpoint = ? AND hit_ts <= ?",
                    (ip_clean, ep_clean, window_start),
                )
                rows = conn.execute(
                    """
                    SELECT hit_ts FROM rate_limit_hits
                    WHERE ip = ? AND endpoint = ? AND hit_ts > ?
                    ORDER BY hit_ts ASC
                    """,
                    (ip_clean, ep_clean, window_start),
                ).fetchall()

                if len(rows) >= max_richieste:
                    oldest_ts = float(rows[0]["hit_ts"] if isinstance(rows[0], sqlite3.Row) else rows[0][0])
                    retry_after = max(1, int(finestra_sec - (now - oldest_ts)) + 1)
                    conn.commit()
                    registra_evento_sicurezza(
                        modulo="RATE_LIMIT",
                        livello_rischio="MEDIO",
                        azione="RATE_LIMIT_EXCEEDED",
                        dettaglio=f"Superato limite {max_richieste}/{finestra_sec}s su {ep_clean}.",
                        utente_o_mittente=ip_clean,
                        contesto=ep_clean,
                    )
                    return False, retry_after

                conn.execute(
                    "INSERT INTO rate_limit_hits (ip, endpoint, hit_ts) VALUES (?, ?, ?)",
                    (ip_clean, ep_clean, now),
                )
                # Periodic housekeeping of stale entries across all keys
                conn.execute("DELETE FROM rate_limit_hits WHERE hit_ts < ?", (now - 3600,))
                conn.commit()
                return True, 0
        except Exception:
            # Safe in-memory fallback if DB is temporarily unavailable
            chiave = (ip_clean, ep_clean)
            coda = _MEMORY_FALLBACK.setdefault(chiave, deque())
            while coda and coda[0] <= window_start:
                coda.popleft()
            if len(coda) >= max_richieste:
                retry_after = max(1, int(finestra_sec - (now - coda[0])) + 1)
                return False, retry_after
            coda.append(now)
            return True, 0
