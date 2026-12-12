"""Persistent SQLite idempotency store for HTTP `Idempotency-Key` replay protection."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Optional

from src.core.config import TZ_ROME
from src.core.db import connection as db_conn


def init_idempotency_table(conn: sqlite3.Connection) -> None:
    """Ensure the `idempotency_keys` table exists."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS idempotency_keys (
            idem_key TEXT NOT NULL,
            endpoint_signature TEXT NOT NULL,
            status_code INTEGER NOT NULL,
            response_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            PRIMARY KEY (idem_key, endpoint_signature)
        )
        """
    )


def leggi_risposta_idempotente(idem_key: str, endpoint_signature: str) -> Optional[tuple[int, dict[str, Any]]]:
    """Return `(status_code, body_dict)` if the key was already processed and has not expired."""
    key_clean = (idem_key or "").strip()
    if not key_clean:
        return None

    now_iso = datetime.now(TZ_ROME).isoformat(timespec="seconds")
    with db_conn.get_connection() as conn:
        init_idempotency_table(conn)
        conn.execute("DELETE FROM idempotency_keys WHERE expires_at <= ?", (now_iso,))
        row = conn.execute(
            """
            SELECT status_code, response_json
            FROM idempotency_keys
            WHERE idem_key = ? AND endpoint_signature = ?
            """,
            (key_clean, endpoint_signature),
        ).fetchone()
        conn.commit()
        if not row:
            return None
        return int(row["status_code"]), json.loads(row["response_json"] or "{}")


def salva_risposta_idempotente(
    idem_key: str,
    endpoint_signature: str,
    status_code: int,
    response_body: dict[str, Any],
    ttl_ore: int = 24,
) -> None:
    """Persist a POST/PUT JSON response for deterministic idempotent replay."""
    key_clean = (idem_key or "").strip()
    if not key_clean:
        return

    now = datetime.now(TZ_ROME)
    now_iso = now.isoformat(timespec="seconds")
    exp_iso = (now + timedelta(hours=ttl_ore)).isoformat(timespec="seconds")
    with db_conn.get_connection() as conn:
        init_idempotency_table(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO idempotency_keys
                (idem_key, endpoint_signature, status_code, response_json, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                key_clean,
                endpoint_signature,
                int(status_code),
                json.dumps(response_body, ensure_ascii=False, default=str),
                now_iso,
                exp_iso,
            ),
        )
        conn.commit()
