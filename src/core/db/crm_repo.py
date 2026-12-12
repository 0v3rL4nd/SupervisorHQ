from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from src.core.config import TZ_ROME
from src.core.db import connection as db_conn


def aggiorna_profilo_crm(
    email_cliente: str,
    ragione_sociale: str | None = None,
    tier_cliente: str | None = None,
    nota_aggiuntiva: str | None = None,
) -> None:
    """Create or update a customer CRM profile and append interaction history notes."""
    email = (email_cliente or "").strip().lower()
    if not email:
        return
    ts = datetime.now(TZ_ROME).strftime("%Y-%m-%d %H:%M:%S")

    with db_conn.get_connection() as conn:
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
    """Aggregate CRM profile, recent tickets, and recent invoices for a customer."""
    email = (email_cliente or "").strip().lower()
    with db_conn.get_connection() as conn:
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
                    "SELECT codice_ticket, problema, priorita, stato, data_creazione "
                    "FROM ticket WHERE LOWER(email_cliente) = ? ORDER BY id DESC LIMIT 5",
                    (email,),
                ).fetchall()
            ]
        except sqlite3.OperationalError:
            tickets = []

        try:
            fatture = [
                dict(r)
                for r in conn.execute(
                    "SELECT numero_fattura, importo, stato, data_emissione "
                    "FROM fatture WHERE LOWER(email_cliente) = ? ORDER BY id DESC LIMIT 5",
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


def lista_clienti_crm(limite: int = 100) -> list[dict[str, Any]]:
    """Return CRM customers enriched with ticket and invoice counts using batch aggregation."""
    try:
        with db_conn.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT email_cliente, ragione_sociale, tier_cliente, note_storiche, ultimo_contatto
                FROM clienti_crm
                ORDER BY ultimo_contatto DESC
                LIMIT ?
                """,
                (limite,),
            ).fetchall()

            tk_counts: dict[str, int] = {}
            fat_counts: dict[str, int] = {}
            try:
                for r in conn.execute(
                    "SELECT LOWER(email_cliente) AS email, COUNT(*) AS cnt FROM ticket GROUP BY LOWER(email_cliente)"
                ).fetchall():
                    if r["email"]:
                        tk_counts[r["email"]] = int(r["cnt"])
            except sqlite3.OperationalError:
                pass
            try:
                for r in conn.execute(
                    "SELECT LOWER(email_cliente) AS email, COUNT(*) AS cnt FROM fatture GROUP BY LOWER(email_cliente)"
                ).fetchall():
                    if r["email"]:
                        fat_counts[r["email"]] = int(r["cnt"])
            except sqlite3.OperationalError:
                pass

            return [
                {
                    "email_cliente": r["email_cliente"],
                    "ragione_sociale": r["ragione_sociale"] or "-",
                    "tier_cliente": r["tier_cliente"] or "STANDARD",
                    "note_storiche": r["note_storiche"] or "",
                    "ultimo_contatto": r["ultimo_contatto"] or "-",
                    "ticket_count": tk_counts.get((r["email_cliente"] or "").strip().lower(), 0),
                    "fatture_count": fat_counts.get((r["email_cliente"] or "").strip().lower(), 0),
                }
                for r in rows
            ]
    except sqlite3.OperationalError:
        return []
