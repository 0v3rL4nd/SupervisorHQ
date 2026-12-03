from __future__ import annotations

from typing import Optional

from src.core.db.connection import get_connection


# --- STATO EMAIL ELABORATE (ISOLAMENTO PER UTENTE) ---
def ottieni_email_elaborata(username: str, msg_id: str) -> Optional[dict]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT stato_ai, reparto_ai, risposta_ai FROM email_elaborate WHERE username = ? AND msg_id = ?",
            (username, msg_id),
        ).fetchone()
        return dict(row) if row else None


def salva_email_elaborata(username: str, msg_id: str, stato_ai: str, reparto_ai: str, risposta_ai: str) -> None:
    with get_connection() as conn:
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
    with get_connection() as conn:
        conn.execute("DELETE FROM email_elaborate WHERE username = ? AND msg_id = ?", (username, msg_id))
        conn.commit()


# --- CRUD SOLUZIONI AZIENDALI ---
def ottieni_tutte_le_soluzioni() -> list[dict]:
    with get_connection() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM soluzioni ORDER BY id ASC").fetchall()]


def crea_soluzione(titolo: str, descrizione: str, prezzo: str, icona: str, prompt_precompilato: str) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO soluzioni (titolo, descrizione, prezzo, icona, prompt_precompilato) VALUES (?, ?, ?, ?, ?)",
            (titolo, descrizione, prezzo, icona, prompt_precompilato),
        )
        conn.commit()
        return int(cur.lastrowid)


def aggiorna_soluzione(
    soluzione_id: int, titolo: str, descrizione: str, prezzo: str, icona: str, prompt_precompilato: str
) -> bool:
    with get_connection() as conn:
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
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM soluzioni WHERE id = ?", (soluzione_id,))
        conn.commit()
        return cur.rowcount > 0