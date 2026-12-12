from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Optional

from src.core.config import TZ_ROME, normalize_role
from src.core.db import connection as db_conn
from src.core.security.passwords import hash_password, verify_password


def autentica_dipendente(username: str, password: str) -> Optional[dict]:
    with db_conn.get_connection() as conn:
        row = conn.execute("SELECT * FROM dipendenti WHERE username = ?", (username,)).fetchone()
        if row and verify_password(password, row["password_hash"]):
            return dict(row)
        return None


def ottieni_dipendente(username: str) -> Optional[dict]:
    with db_conn.get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, username, nome_completo, ruolo, reparto,
                   email_aziendale, google_token_path, google_collegato
            FROM dipendenti
            WHERE username = ?
            """,
            (username,),
        ).fetchone()
        return dict(row) if row else None


def lista_dipendenti() -> list[dict]:
    with db_conn.get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, username, nome_completo, ruolo, reparto,
                   email_aziendale, google_collegato
            FROM dipendenti
            ORDER BY nome_completo ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def ottieni_assegnazioni_dipendente(username: str) -> list[dict[str, str]]:
    """Restituisce tutte le coppie (ruolo, reparto) dell'utente, con fallback su `dipendenti`."""
    with db_conn.get_connection() as conn:
        try:
            rows = conn.execute(
                "SELECT ruolo, reparto FROM dipendenti_ruoli WHERE username = ? ORDER BY id ASC",
                (username,),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []

        if rows:
            return [
                {"ruolo": normalize_role(r["ruolo"]), "reparto": (r["reparto"] or "Generale").strip()}
                for r in rows
            ]

        dip = conn.execute("SELECT ruolo, reparto FROM dipendenti WHERE username = ?", (username,)).fetchone()
        if not dip:
            return []
        return [{"ruolo": normalize_role(dip["ruolo"]), "reparto": (dip["reparto"] or "Generale").strip()}]


def imposta_assegnazioni_dipendente(username: str, assegnazioni: list[dict[str, str]]) -> list[dict[str, str]]:
    """Sostituisce le assegnazioni (ruolo, reparto) dell'utente e sincronizza il profilo primario."""
    pulite: list[dict[str, str]] = []
    viste: set[tuple[str, str]] = set()
    for item in assegnazioni:
        ruolo = normalize_role(item.get("ruolo"))
        reparto = (item.get("reparto") or "Generale").strip()
        if (ruolo, reparto) not in viste:
            viste.add((ruolo, reparto))
            pulite.append({"ruolo": ruolo, "reparto": reparto})

    if not pulite:
        raise ValueError("Un dipendente deve avere almeno una assegnazione (ruolo, reparto).")

    with db_conn.get_connection() as conn:
        conn.execute("DELETE FROM dipendenti_ruoli WHERE username = ?", (username,))
        conn.executemany(
            "INSERT INTO dipendenti_ruoli (username, ruolo, reparto) VALUES (?, ?, ?)",
            [(username, item["ruolo"], item["reparto"]) for item in pulite],
        )
        primaria = pulite[0]
        conn.execute(
            "UPDATE dipendenti SET ruolo = ?, reparto = ? WHERE username = ?",
            (primaria["ruolo"], primaria["reparto"], username),
        )
        conn.commit()
    return pulite


def aggiorna_google_dipendente(username: str, token_path: str, email_google: Optional[str] = None) -> bool:
    with db_conn.get_connection() as conn:
        if email_google:
            cursor = conn.execute(
                """
                UPDATE dipendenti
                SET google_token_path = ?, google_collegato = 1, email_aziendale = ?
                WHERE username = ?
                """,
                (token_path, email_google, username),
            )
        else:
            cursor = conn.execute(
                "UPDATE dipendenti SET google_token_path = ?, google_collegato = 1 WHERE username = ?",
                (token_path, username),
            )
        conn.commit()
        return cursor.rowcount > 0


def crea_dipendente(
    username: str,
    password: str,
    nome_completo: str,
    ruolo: str = "operatore",
    reparto: str = "Generale",
) -> dict[str, Any]:
    """Crea un nuovo dipendente con password PBKDF2 e assegnazione iniziale (ruolo, reparto)."""
    uname = (username or "").strip()
    if not uname:
        raise ValueError("Lo username è obbligatorio.")
    if len((password or "").strip()) < 8:
        raise ValueError("La password deve contenere almeno 8 caratteri.")

    ruolo_norm = normalize_role(ruolo)
    reparto_clean = (reparto or "Generale").strip() or "Generale"
    nome_clean = (nome_completo or uname).strip() or uname
    pwd_hash = hash_password(password.strip())

    with db_conn.get_connection() as conn:
        esistente = conn.execute(
            "SELECT 1 FROM dipendenti WHERE LOWER(username) = ?",
            (uname.lower(),),
        ).fetchone()
        if esistente:
            raise ValueError(f"Lo username '{uname}' è già registrato.")

        conn.execute(
            """
            INSERT INTO dipendenti (username, password_hash, nome_completo, ruolo, reparto)
            VALUES (?, ?, ?, ?, ?)
            """,
            (uname, pwd_hash, nome_clean, ruolo_norm, reparto_clean),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO dipendenti_ruoli (username, ruolo, reparto)
            VALUES (?, ?, ?)
            """,
            (uname, ruolo_norm, reparto_clean),
        )
        conn.commit()

    return {
        "username": uname,
        "nome_completo": nome_clean,
        "ruolo": ruolo_norm,
        "reparto": reparto_clean,
        "assegnazioni": [{"ruolo": ruolo_norm, "reparto": reparto_clean}],
    }


def elimina_dipendente(username: str) -> bool:
    """Elimina un dipendente, le sue assegnazioni multi-ruolo e revoca le eventuali sessioni attive."""
    uname = (username or "").strip()
    if not uname:
        return False
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        conn.execute("DELETE FROM dipendenti_ruoli WHERE username = ?", (uname,))
        conn.execute("DELETE FROM account_lockouts WHERE LOWER(username) = ?", (uname.lower(),))
        conn.execute(
            """
            UPDATE active_sessions
            SET revoked = 1, revoked_by = 'user_deleted', revoked_at = ?
            WHERE username = ? AND revoked = 0
            """,
            (now_str, uname),
        )
        cur = conn.execute("DELETE FROM dipendenti WHERE username = ?", (uname,))
        conn.commit()
        return cur.rowcount > 0