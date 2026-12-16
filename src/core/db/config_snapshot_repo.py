"""SQLite persistence repository for Config-as-Code snapshots and transactional rollback."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Optional

from src.core.config import TZ_ROME, normalize_role
from src.core.db import connection as db_conn
from src.core.db import security_repo


def _assicura_tabella_snapshots(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS config_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            created_by TEXT NOT NULL,
            source TEXT NOT NULL,
            summary TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            diff_json TEXT NOT NULL
        )
        """
    )


def salva_config_snapshot(
    *,
    created_by: str,
    source: str,
    summary: str,
    snapshot_data: dict[str, Any],
    diff_data: dict[str, Any],
) -> int:
    """Persist a pre-change configuration snapshot on SQLite and return its snapshot ID."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with db_conn.get_connection() as conn:
        _assicura_tabella_snapshots(conn)
        cur = conn.execute(
            """
            INSERT INTO config_snapshots
                (created_at, created_by, source, summary, snapshot_json, diff_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                now_str,
                created_by,
                source,
                summary[:300],
                json.dumps(snapshot_data, ensure_ascii=False),
                json.dumps(diff_data, ensure_ascii=False),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def lista_config_snapshots(limite: int = 20) -> list[dict[str, Any]]:
    """Return recent Config-as-Code rollback snapshots (metadata + diff summary)."""
    with db_conn.get_connection() as conn:
        _assicura_tabella_snapshots(conn)
        rows = conn.execute(
            """
            SELECT id, created_at, created_by, source, summary, diff_json
            FROM config_snapshots
            ORDER BY id DESC
            LIMIT ?
            """,
            (limite,),
        ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            result.append(
                {
                    "id": int(r["id"]),
                    "created_at": r["created_at"],
                    "created_by": r["created_by"],
                    "source": r["source"],
                    "summary": r["summary"],
                    "diff": json.loads(r["diff_json"] or "{}"),
                }
            )
        return result


def ottieni_config_snapshot(snapshot_id: int) -> Optional[dict[str, Any]]:
    """Fetch a single Config-as-Code snapshot including full state JSON."""
    with db_conn.get_connection() as conn:
        _assicura_tabella_snapshots(conn)
        row = conn.execute(
            """
            SELECT id, created_at, created_by, source, summary, snapshot_json, diff_json
            FROM config_snapshots
            WHERE id = ?
            """,
            (snapshot_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "id": int(row["id"]),
            "created_at": row["created_at"],
            "created_by": row["created_by"],
            "source": row["source"],
            "summary": row["summary"],
            "snapshot": json.loads(row["snapshot_json"] or "{}"),
            "diff": json.loads(row["diff_json"] or "{}"),
        }


def ripristina_config_snapshot_db(snapshot_data: dict[str, Any], restored_by: str) -> dict[str, int]:
    """Atomically restore Catalogo, Policy Matrix, and Users/Roles assignments from a snapshot."""
    now_str = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    catalogo = snapshot_data.get("catalogo") or []
    policy_rules = snapshot_data.get("policy_rules") or []
    utenti = snapshot_data.get("utenti") or []

    with db_conn.get_connection() as conn:
        try:
            conn.execute("BEGIN")

            # 1. Restore Catalogo (`soluzioni`)
            conn.execute("DELETE FROM soluzioni")
            for item in catalogo:
                conn.execute(
                    """
                    INSERT INTO soluzioni (titolo, descrizione, prezzo, icona, prompt_precompilato)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        item["titolo"],
                        item["descrizione"],
                        item["prezzo"],
                        item.get("icona") or "🚀",
                        item["prompt_precompilato"],
                    ),
                )

            # 2. Restore Policy Matrix (`policy_rules`)
            conn.execute("DELETE FROM policy_rules")
            for rule in policy_rules:
                depts = rule.get("allowed_departments")
                depts_json = json.dumps(depts, ensure_ascii=False) if depts is not None else None
                conn.execute(
                    """
                    INSERT INTO policy_rules
                        (tool_name, allowed_roles_json, allowed_agents_json, allowed_departments_json,
                         base_autonomy, max_auto_amount, updated_by, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rule["tool_name"],
                        json.dumps(rule.get("allowed_roles") or [], ensure_ascii=False),
                        json.dumps(rule.get("allowed_agents") or [], ensure_ascii=False),
                        depts_json,
                        rule["base_autonomy"],
                        rule.get("max_auto_amount"),
                        f"rollback:{restored_by}",
                        now_str,
                    ),
                )

            # 3. Restore User Role Assignments (`dipendenti_ruoli` & primary role/dept on `dipendenti`)
            restored_users = 0
            for u in utenti:
                username = u.get("username")
                assegnazioni = u.get("assegnazioni") or []
                if not username or not assegnazioni:
                    continue
                exists = conn.execute(
                    "SELECT 1 FROM dipendenti WHERE username = ?",
                    (username,),
                ).fetchone()
                if not exists:
                    continue
                conn.execute("DELETE FROM dipendenti_ruoli WHERE username = ?", (username,))
                cleaned = [
                    (username, normalize_role(a.get("ruolo")), (a.get("reparto") or "Generale").strip())
                    for a in assegnazioni
                ]
                conn.executemany(
                    "INSERT OR IGNORE INTO dipendenti_ruoli (username, ruolo, reparto) VALUES (?, ?, ?)",
                    cleaned,
                )
                primary = cleaned[0]
                conn.execute(
                    "UPDATE dipendenti SET ruolo = ?, reparto = ? WHERE username = ?",
                    (primary[1], primary[2], username),
                )
                restored_users += 1

            conn.commit()
        except Exception:
            conn.rollback()
            raise

    security_repo._POLICY_RULES_VERSION += 1
    return {
        "catalogo_restored": len(catalogo),
        "policy_rules_restored": len(policy_rules),
        "utenti_restored": restored_users,
    }
