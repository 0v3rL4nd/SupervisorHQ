from __future__ import annotations

from typing import Optional

from src.core.db import connection as db_conn


def ottieni_email_elaborata(username: str, msg_id: str) -> Optional[dict]:
    """Fetch AI triage state for a specific user's Gmail message."""
    with db_conn.get_connection() as conn:
        row = conn.execute(
            "SELECT stato_ai, reparto_ai, risposta_ai FROM email_elaborate WHERE username = ? AND msg_id = ?",
            (username, msg_id),
        ).fetchone()
        return dict(row) if row else None


def salva_email_elaborata(username: str, msg_id: str, stato_ai: str, reparto_ai: str, risposta_ai: str) -> None:
    """Upsert AI triage state for a specific user's Gmail message."""
    with db_conn.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO email_elaborate (username, msg_id, stato_ai, reparto_ai, risposta_ai)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(username, msg_id) DO UPDATE SET
                stato_ai = excluded.stato_ai,
                reparto_ai = excluded.reparto_ai,
                risposta_ai = excluded.risposta_ai,
                data_elaborazione = CURRENT_TIMESTAMP
            """,
            (username, msg_id, stato_ai, reparto_ai, risposta_ai),
        )
        conn.commit()


def elimina_email_elaborata(username: str, msg_id: str) -> None:
    """Remove saved AI triage state for a Gmail message."""
    with db_conn.get_connection() as conn:
        conn.execute("DELETE FROM email_elaborate WHERE username = ? AND msg_id = ?", (username, msg_id))
        conn.commit()
