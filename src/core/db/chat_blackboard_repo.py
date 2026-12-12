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
