from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Optional

from src.core.config import TZ_ROME
from src.core.db import connection as db_conn


def imposta_acl_documento(
    filename: str,
    reparti_autorizzati: list[str],
    ruoli_autorizzati: list[str] | None = None,
    livello_riservatezza: str = "INTERNO",
    caricato_da: str = "sistema",
) -> None:
    """Save or update access-control metadata for a single Knowledge Base document."""
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    ruoli = ruoli_autorizzati or ["admin", "manager", "operatore"]
    with db_conn.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO documenti_acl
                (filename, reparti_autorizzati_json, ruoli_autorizzati_json, livello_riservatezza, caricato_da, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(filename) DO UPDATE SET
                reparti_autorizzati_json = excluded.reparti_autorizzati_json,
                ruoli_autorizzati_json = excluded.ruoli_autorizzati_json,
                livello_riservatezza = excluded.livello_riservatezza,
                caricato_da = excluded.caricato_da
            """,
            (
                filename,
                json.dumps(reparti_autorizzati, ensure_ascii=False),
                json.dumps(ruoli, ensure_ascii=False),
                livello_riservatezza.upper(),
                caricato_da,
                ts,
            ),
        )
        conn.commit()


def ottieni_acl_documento(filename: str) -> Optional[dict[str, Any]]:
    """Return the ACL policy associated with a specific Knowledge Base file."""
    try:
        with db_conn.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM documenti_acl WHERE filename = ?",
                (filename,),
            ).fetchone()
            if not row:
                return None
            return {
                "filename": row["filename"],
                "reparti_autorizzati": json.loads(row["reparti_autorizzati_json"] or "[]"),
                "ruoli_autorizzati": json.loads(row["ruoli_autorizzati_json"] or "[]"),
                "livello_riservatezza": row["livello_riservatezza"],
                "caricato_da": row["caricato_da"],
                "created_at": row["created_at"],
            }
    except sqlite3.OperationalError:
        return None


def utente_puo_leggere_documento(
    filename: str,
    assegnazioni: list[dict[str, str]],
    is_admin: bool = False,
) -> tuple[bool, str]:
    """Verify whether a user with the given (role, department) assignments can read a document."""
    if is_admin:
        return True, "Accesso admin globale."

    acl = ottieni_acl_documento(filename)
    if not acl:
        return True, "Documento standard senza restrizioni."

    reparti_ammessi = {r.strip().lower() for r in acl["reparti_autorizzati"]}
    ruoli_ammessi = {r.strip().lower() for r in acl["ruoli_autorizzati"]}

    for a in assegnazioni:
        rep = (a.get("reparto") or "").strip().lower()
        ruolo = (a.get("ruolo") or "").strip().lower()
        rep_ok = (not reparti_ammessi) or ("tutti" in reparti_ammessi) or (rep in reparti_ammessi)
        ruolo_ok = (not ruoli_ammessi) or (ruolo in ruoli_ammessi)
        if rep_ok and ruolo_ok:
            return True, "Autorizzato."

    return False, (
        f"Documento '{filename}' riservato ({acl['livello_riservatezza']}) "
        f"ai reparti {acl['reparti_autorizzati']} / ruoli {acl['ruoli_autorizzati']}."
    )
