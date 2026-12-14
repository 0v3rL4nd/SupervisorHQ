from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from src.core.config import TZ_ROME
from src.core.db import connection as db_conn


def salva_messaggio_chat_interna(
    username: str,
    ruolo_msg: str,
    contenuto: str,
    session_id: str = "default",
    agenti_coinvolti: list[str] | None = None,
    latency_ms: int | None = None,
) -> None:
    """Persist an internal chat turn in SQLite."""
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO chat_interna_messaggi
                (username, session_id, ruolo_msg, contenuto, agenti_coinvolti_json, latency_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                username,
                session_id,
                ruolo_msg,
                contenuto,
                json.dumps(agenti_coinvolti or [], ensure_ascii=False),
                latency_ms,
                ts,
            ),
        )
        conn.commit()


def ottieni_storico_chat_interna(username: str, session_id: str = "default", limite: int = 20) -> list[dict[str, Any]]:
    """Load the latest internal chat messages for a user session in chronological order."""
    with db_conn.get_connection() as conn:
        rows = conn.execute(
            """
            SELECT ruolo_msg, contenuto, agenti_coinvolti_json, latency_ms, created_at
            FROM chat_interna_messaggi
            WHERE username = ? AND session_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (username, session_id, limite),
        ).fetchall()
        risultati = []
        for r in reversed(rows):
            item = dict(r)
            item["agenti_coinvolti"] = json.loads(item.pop("agenti_coinvolti_json") or "[]")
            risultati.append(item)
        return risultati


def salva_stato_blackboard(
    *,
    task_id: str,
    richiedente: str,
    stato: str,
    piano: list[dict[str, Any]],
    contributi: dict[str, Any],
    delegation_chain: list[str],
    iterazioni: int = 0,
    obiettivo_globale: str = "",
) -> None:
    """Upsert collaborative blackboard execution state."""
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO task_collaborativi (
                task_id, richiedente, stato, obiettivo_globale,
                piano_json, contributi_json, delegation_chain_json, iterazioni, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                stato = excluded.stato,
                obiettivo_globale = excluded.obiettivo_globale,
                piano_json = excluded.piano_json,
                contributi_json = excluded.contributi_json,
                delegation_chain_json = excluded.delegation_chain_json,
                iterazioni = excluded.iterazioni,
                updated_at = excluded.updated_at
            """,
            (
                task_id,
                richiedente,
                stato,
                obiettivo_globale,
                json.dumps(piano, ensure_ascii=False, default=str),
                json.dumps(contributi, ensure_ascii=False, default=str),
                json.dumps(delegation_chain, ensure_ascii=False),
                int(iterazioni),
                ts,
            ),
        )
        conn.commit()


def lista_task_collaborativi(limite: int = 50) -> list[dict[str, Any]]:
    """Return collaborative blackboard task history ordered by last update."""
    try:
        with db_conn.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT task_id, richiedente, stato, obiettivo_globale,
                       piano_json, contributi_json, delegation_chain_json, iterazioni, updated_at
                FROM task_collaborativi
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limite,),
            ).fetchall()
            return [
                {
                    "task_id": r["task_id"],
                    "richiedente": r["richiedente"],
                    "stato": r["stato"],
                    "obiettivo_globale": r["obiettivo_globale"] or "",
                    "piano": json.loads(r["piano_json"] or "[]"),
                    "contributi": json.loads(r["contributi_json"] or "{}"),
                    "delegation_chain": json.loads(r["delegation_chain_json"] or "[]"),
                    "iterazioni": int(r["iterazioni"] or 0),
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
    except sqlite3.OperationalError:
        return []

def salva_messaggio_chat_portale(
    email_cliente: str,
    ruolo_msg: str,
    contenuto: str,
    session_id: str = "default",
    allegato_nome: str | None = None,
    azione_proposta: dict[str, Any] | None = None,
) -> None:
    """Persist a customer portal chat turn in SQLite."""
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    email_norm = (email_cliente or "").strip().lower()
    with db_conn.get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS portal_chat_messaggi (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email_cliente TEXT NOT NULL,
                session_id TEXT NOT NULL DEFAULT 'default',
                ruolo_msg TEXT NOT NULL,
                contenuto TEXT NOT NULL,
                allegato_nome TEXT,
                azione_proposta_json TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO portal_chat_messaggi
                (email_cliente, session_id, ruolo_msg, contenuto, allegato_nome, azione_proposta_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                email_norm,
                session_id,
                ruolo_msg,
                contenuto,
                allegato_nome,
                json.dumps(azione_proposta, ensure_ascii=False) if azione_proposta else None,
                ts,
            ),
        )
        conn.commit()


def ottieni_storico_chat_portale(
    email_cliente: str,
    session_id: str = "default",
    limite: int = 30,
) -> list[dict[str, Any]]:
    """Load the latest customer portal chat messages in chronological order."""
    email_norm = (email_cliente or "").strip().lower()
    if not email_norm:
        return []
    try:
        with db_conn.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT ruolo_msg, contenuto, allegato_nome, azione_proposta_json, created_at
                FROM portal_chat_messaggi
                WHERE email_cliente = ? AND session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (email_norm, session_id, limite),
            ).fetchall()
            risultati = []
            for r in reversed(rows):
                item = dict(r)
                raw_az = item.pop("azione_proposta_json", None)
                item["azione_proposta"] = json.loads(raw_az) if raw_az else None
                risultati.append(item)
            return risultati
    except sqlite3.OperationalError:
        return []