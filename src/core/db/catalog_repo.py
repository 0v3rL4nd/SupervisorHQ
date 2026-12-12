from __future__ import annotations

from src.core.db import connection as db_conn


def ottieni_tutte_le_soluzioni() -> list[dict]:
    """Return all catalog solutions ordered by ID."""
    with db_conn.get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM soluzioni ORDER BY id ASC").fetchall()]


def crea_soluzione(titolo: str, descrizione: str, prezzo: str, icona: str, prompt_precompilato: str) -> int:
    """Insert a new catalog solution and return its primary key."""
    with db_conn.get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO soluzioni (titolo, descrizione, prezzo, icona, prompt_precompilato) VALUES (?, ?, ?, ?, ?)",
            (titolo, descrizione, prezzo, icona, prompt_precompilato),
        )
        conn.commit()
        return int(cur.lastrowid)


def aggiorna_soluzione(
    soluzione_id: int, titolo: str, descrizione: str, prezzo: str, icona: str, prompt_precompilato: str
) -> bool:
    """Update an existing catalog solution by ID."""
    with db_conn.get_connection() as conn:
        cur = conn.execute(
            """
            UPDATE soluzioni
            SET titolo = ?, descrizione = ?, prezzo = ?, icona = ?, prompt_precompilato = ?
            WHERE id = ?
            """,
            (titolo, descrizione, prezzo, icona, prompt_precompilato, soluzione_id),
        )
        conn.commit()
        return cur.rowcount > 0


def elimina_soluzione(soluzione_id: int) -> bool:
    """Delete a catalog solution by ID."""
    with db_conn.get_connection() as conn:
        cur = conn.execute("DELETE FROM soluzioni WHERE id = ?", (soluzione_id,))
        conn.commit()
        return cur.rowcount > 0
