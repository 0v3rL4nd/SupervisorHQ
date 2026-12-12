from __future__ import annotations

import sqlite3
from typing import Any, Optional

from src.core.db import connection as db_conn


def lista_tutti_ticket() -> list[dict[str, Any]]:
    """Return all support tickets ordered from newest to oldest."""
    try:
        with db_conn.get_connection() as conn:
            colonne = {r[1] for r in conn.execute("PRAGMA table_info(ticket)").fetchall()}
            if not colonne:
                return []
            select_agg = "data_aggiornamento" if "data_aggiornamento" in colonne else "NULL AS data_aggiornamento"
            rows = conn.execute(
                f"""
                SELECT codice_ticket, email_cliente, problema, priorita, stato, data_creazione, {select_agg}
                FROM ticket
                ORDER BY id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        return []


def get_ticket_by_code(codice_ticket: str) -> Optional[dict[str, Any]]:
    """Fetch a single support ticket by its code (case-insensitive)."""
    code = (codice_ticket or "").strip()
    if not code:
        return None
    try:
        with db_conn.get_connection() as conn:
            colonne = {r[1] for r in conn.execute("PRAGMA table_info(ticket)").fetchall()}
            if not colonne:
                return None
            select_agg = "data_aggiornamento" if "data_aggiornamento" in colonne else "NULL AS data_aggiornamento"
            row = conn.execute(
                f"""
                SELECT codice_ticket, email_cliente, problema, priorita, stato, data_creazione, {select_agg}
                FROM ticket
                WHERE UPPER(codice_ticket) = UPPER(?)
                """,
                (code,),
            ).fetchone()
            return dict(row) if row else None
    except sqlite3.OperationalError:
        return None
