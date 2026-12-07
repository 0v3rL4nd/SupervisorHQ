from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from src.core.db.connection import TZ_ROME, get_connection


# ==============================================================================
# 1. ACL GRANULARE DOCUMENTI RAG
# ==============================================================================
def imposta_acl_documento(
    filename: str,
    reparti_autorizzati: list[str],
    ruoli_autorizzati: list[str] | None = None,
    livello_riservatezza: str = "INTERNO",
    caricato_da: str = "sistema",
) -> None:
    """Salva o aggiorna i permessi di accesso per un singolo documento della Knowledge Base."""
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    ruoli = ruoli_autorizzati or ["admin", "manager", "operatore"]
    with get_connection() as conn:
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
    """Restituisce la policy ACL associata a uno specifico file della KB."""
    try:
        with get_connection() as conn:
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
    """
    Verifica se l'utente (con le sue coppie ruolo/reparto) è autorizzato a leggere
    i chunk estratti dal documento `filename`.
    """
    if is_admin:
        return True, "Accesso admin globale."

    acl = ottieni_acl_documento(filename)
    if not acl:
        # Documenti legacy senza ACL esplicita: visibili ai reparti interni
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


# ==============================================================================
# 2. PROFILO CRM CLIENTE UNIFICATO
# ==============================================================================
def aggiorna_profilo_crm(
    email_cliente: str,
    ragione_sociale: str | None = None,
    tier_cliente: str | None = None,
    nota_aggiuntiva: str | None = None,
) -> None:
    """Aggiorna anagrafica e storico interazioni del cliente su SQLite."""
    email = (email_cliente or "").strip().lower()
    if not email:
        return
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")

    with get_connection() as conn:
        esistente = conn.execute(
            "SELECT ragione_sociale, tier_cliente, note_storiche FROM clienti_crm WHERE email_cliente = ?",
            (email,),
        ).fetchone()

        rs = ragione_sociale or (esistente["ragione_sociale"] if esistente else None)
        tier = (tier_cliente or (esistente["tier_cliente"] if esistente else "STANDARD")).upper()
        note_prec = (esistente["note_storiche"] or "") if esistente else ""
        if nota_aggiuntiva:
            nuova_riga = f"[{ts}] {nota_aggiuntiva.strip()}"
            note_finali = f"{note_prec}\n{nuova_riga}".strip()[-4000:]
        else:
            note_finali = note_prec

        conn.execute(
            """
            INSERT INTO clienti_crm (email_cliente, ragione_sociale, tier_cliente, note_storiche, ultimo_contatto)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(email_cliente) DO UPDATE SET
                ragione_sociale = excluded.ragione_sociale,
                tier_cliente = excluded.tier_cliente,
                note_storiche = excluded.note_storiche,
                ultimo_contatto = excluded.ultimo_contatto
            """,
            (email, rs, tier, note_finali, ts),
        )
        conn.commit()


def ottieni_contesto_crm_cliente(email_cliente: str) -> dict[str, Any]:
    """Aggrega profilo CRM, ticket recenti e fatture del cliente per arricchire gli agenti."""
    email = (email_cliente or "").strip().lower()
    with get_connection() as conn:
        crm_row = conn.execute("SELECT * FROM clienti_crm WHERE email_cliente = ?", (email,)).fetchone()
        profilo = dict(crm_row) if crm_row else {
            "email_cliente": email,
            "ragione_sociale": None,
            "tier_cliente": "STANDARD",
            "note_storiche": "",
            "ultimo_contatto": None,
        }

        try:
            tickets = [
                dict(r)
                for r in conn.execute(
                    "SELECT codice_ticket, problema, priorita, stato, data_creazione FROM ticket WHERE LOWER(email_cliente) = ? ORDER BY id DESC LIMIT 5",
                    (email,),
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            tickets = []

        try:
            fatture = [
                dict(r)
                for r in conn.execute(
                    "SELECT numero_fattura, importo, stato, data_emissione FROM fatture WHERE LOWER(email_cliente) = ? ORDER BY id DESC LIMIT 5",
                    (email,),
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            fatture = []

    return {
        "profilo": profilo,
        "ticket_recenti": tickets,
        "fatture_recenti": fatture,
    }


# ==============================================================================
# 3. MEMORIA CONVERSAZIONALE CHAT INTERNA & STATO BLACKBOARD
# ==============================================================================
def salva_messaggio_chat_interna(
    username: str,
    ruolo_msg: str,
    contenuto: str,
    session_id: str = "default",
    agenti_coinvolti: list[str] | None = None,
    latency_ms: int | None = None,
) -> None:
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with get_connection() as conn:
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
    with get_connection() as conn:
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
    task_id: str,
    richiedente: str,
    stato: str,
    piano: list[dict[str, Any]],
    contributi: dict[str, Any],
    delegation_chain: list[str],
    iterazioni: int,
) -> None:
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO task_collaborativi
                (task_id, richiedente, stato, piano_json, contributi_json, delegation_chain_json, iterazioni, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                stato = excluded.stato,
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
                json.dumps(piano, ensure_ascii=False),
                json.dumps(contributi, ensure_ascii=False),
                json.dumps(delegation_chain, ensure_ascii=False),
                iterazioni,
                ts,
            ),
        )
        conn.commit()

def lista_task_collaborativi(limite: int = 50) -> list[dict[str, Any]]:
    """Restituisce lo storico delle esecuzioni della BlackboardCollaborativa."""
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT task_id, richiedente, stato, piano_json, contributi_json,
                       delegation_chain_json, iterazioni, updated_at
                FROM task_collaborativi
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limite,),
            ).fetchall()
            risultati: list[dict[str, Any]] = []
            for r in rows:
                risultati.append({
                    "task_id": r["task_id"],
                    "richiedente": r["richiedente"],
                    "stato": r["stato"],
                    "piano": json.loads(r["piano_json"] or "[]"),
                    "contributi": json.loads(r["contributi_json"] or "{}"),
                    "delegation_chain": json.loads(r["delegation_chain_json"] or "[]"),
                    "iterazioni": int(r["iterazioni"] or 0),
                    "updated_at": r["updated_at"],
                })
            return risultati
    except sqlite3.OperationalError:
        return []


def lista_clienti_crm(limite: int = 100) -> list[dict[str, Any]]:
    """Restituisce l'elenco dei clienti CRM arricchito con conteggio ticket e fatture."""
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT email_cliente, ragione_sociale, tier_cliente, note_storiche, ultimo_contatto
                FROM clienti_crm
                ORDER BY ultimo_contatto DESC
                LIMIT ?
                """,
                (limite,),
            ).fetchall()

            clienti: list[dict[str, Any]] = []
            for r in rows:
                email = (r["email_cliente"] or "").strip().lower()
                tk_count = 0
                fat_count = 0
                try:
                    tk_count = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM ticket WHERE LOWER(email_cliente) = ?",
                            (email,),
                        ).fetchone()[0]
                    )
                except sqlite3.OperationalError:
                    pass
                try:
                    fat_count = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM fatture WHERE LOWER(email_cliente) = ?",
                            (email,),
                        ).fetchone()[0]
                    )
                except sqlite3.OperationalError:
                    pass

                clienti.append({
                    "email_cliente": r["email_cliente"],
                    "ragione_sociale": r["ragione_sociale"] or "-",
                    "tier_cliente": r["tier_cliente"] or "STANDARD",
                    "note_storiche": r["note_storiche"] or "",
                    "ultimo_contatto": r["ultimo_contatto"] or "-",
                    "ticket_count": tk_count,
                    "fatture_count": fat_count,
                })
            return clienti
    except sqlite3.OperationalError:
        return []

def lista_task_collaborativi(limite: int = 50) -> list[dict[str, Any]]:
    """Restituisce lo storico delle esecuzioni della BlackboardCollaborativa."""
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT task_id, richiedente, stato, piano_json, contributi_json,
                       delegation_chain_json, iterazioni, updated_at
                FROM task_collaborativi
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limite,),
            ).fetchall()
            risultati: list[dict[str, Any]] = []
            for r in rows:
                risultati.append({
                    "task_id": r["task_id"],
                    "richiedente": r["richiedente"],
                    "stato": r["stato"],
                    "piano": json.loads(r["piano_json"] or "[]"),
                    "contributi": json.loads(r["contributi_json"] or "{}"),
                    "delegation_chain": json.loads(r["delegation_chain_json"] or "[]"),
                    "iterazioni": int(r["iterazioni"] or 0),
                    "updated_at": r["updated_at"],
                })
            return risultati
    except sqlite3.OperationalError:
        return []


def lista_clienti_crm(limite: int = 100) -> list[dict[str, Any]]:
    """Restituisce l'elenco dei clienti CRM arricchito con conteggio ticket e fatture."""
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """
                SELECT email_cliente, ragione_sociale, tier_cliente, note_storiche, ultimo_contatto
                FROM clienti_crm
                ORDER BY ultimo_contatto DESC
                LIMIT ?
                """,
                (limite,),
            ).fetchall()

            clienti: list[dict[str, Any]] = []
            for r in rows:
                email = (r["email_cliente"] or "").strip().lower()
                tk_count = 0
                fat_count = 0
                try:
                    tk_count = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM ticket WHERE LOWER(email_cliente) = ?",
                            (email,),
                        ).fetchone()[0]
                    )
                except sqlite3.OperationalError:
                    pass
                try:
                    fat_count = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM fatture WHERE LOWER(email_cliente) = ?",
                            (email,),
                        ).fetchone()[0]
                    )
                except sqlite3.OperationalError:
                    pass

                clienti.append({
                    "email_cliente": r["email_cliente"],
                    "ragione_sociale": r["ragione_sociale"] or "-",
                    "tier_cliente": r["tier_cliente"] or "STANDARD",
                    "note_storiche": r["note_storiche"] or "",
                    "ultimo_contatto": r["ultimo_contatto"] or "-",
                    "ticket_count": tk_count,
                    "fatture_count": fat_count,
                })
            return clienti
    except sqlite3.OperationalError:
        return []

def _assicura_tabella_blackboard(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS task_collaborativi (
            task_id TEXT PRIMARY KEY,
            richiedente TEXT NOT NULL,
            stato TEXT NOT NULL DEFAULT 'IN_CORSO',
            obiettivo_globale TEXT DEFAULT '',
            piano_json TEXT NOT NULL DEFAULT '[]',
            contributi_json TEXT NOT NULL DEFAULT '{}',
            delegation_chain_json TEXT NOT NULL DEFAULT '[]',
            iterazioni INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
        """
    )
    esistenti = {r[1] for r in conn.execute("PRAGMA table_info(task_collaborativi)").fetchall()}
    colonne_attese = {
        "obiettivo_globale": "TEXT DEFAULT ''",
        "piano_json": "TEXT NOT NULL DEFAULT '[]'",
        "contributi_json": "TEXT NOT NULL DEFAULT '{}'",
        "delegation_chain_json": "TEXT NOT NULL DEFAULT '[]'",
        "iterazioni": "INTEGER NOT NULL DEFAULT 0",
        "updated_at": "TEXT NOT NULL DEFAULT ''",
    }
    for col, ddl in colonne_attese.items():
        if col not in esistenti:
            conn.execute(f"ALTER TABLE task_collaborativi ADD COLUMN {col} {ddl}")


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
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        _assicura_tabella_blackboard(conn)
        conn.execute(
            """
            INSERT INTO task_collaborativi (
                task_id, richiedente, stato, obiettivo_globale,
                piano_json, contributi_json, delegation_chain_json, iterazioni, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
                stato = excluded.stato,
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
                now_iso,
            ),
        )
        conn.commit()


def lista_task_collaborativi(limite: int = 50) -> list[dict[str, Any]]:
    """Restituisce lo storico delle esecuzioni della BlackboardCollaborativa."""
    with get_connection() as conn:
        _assicura_tabella_blackboard(conn)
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
        risultati: list[dict[str, Any]] = []
        for r in rows:
            risultati.append({
                "task_id": r["task_id"],
                "richiedente": r["richiedente"],
                "stato": r["stato"],
                "obiettivo_globale": r["obiettivo_globale"] or "",
                "piano": json.loads(r["piano_json"] or "[]"),
                "contributi": json.loads(r["contributi_json"] or "{}"),
                "delegation_chain": json.loads(r["delegation_chain_json"] or "[]"),
                "iterazioni": int(r["iterazioni"] or 0),
                "updated_at": r["updated_at"],
            })
        return risultati