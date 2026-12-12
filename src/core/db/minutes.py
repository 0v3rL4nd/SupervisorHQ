from __future__ import annotations

import json
from typing import Optional

from src.core.db import connection as db_conn


def salva_verbale_con_azioni(
    username: str,
    titolo: str,
    fonte: str,
    testo_originale: str,
    riepilogo: str,
    azioni: list[dict],
) -> int:
    """Salva un verbale e tutte le azioni estratte in stato iniziale DA_CONFERMARE."""
    with db_conn.get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO verbali (username_creatore, titolo, fonte, testo_originale, riepilogo) VALUES (?, ?, ?, ?, ?)",
            (username, titolo, fonte, testo_originale, riepilogo),
        )
        verbale_id = int(cur.lastrowid)
        for az in azioni:
            conn.execute(
                """
                INSERT INTO verbali_azioni
                (verbale_id, tipo, descrizione, payload_json, stato, assegnatario_username, agente_competente)
                VALUES (?, ?, ?, ?, 'DA_CONFERMARE', ?, ?)
                """,
                (
                    verbale_id,
                    az["tipo"],
                    az["descrizione"],
                    json.dumps(az.get("payload", {}), ensure_ascii=False),
                    az.get("assegnatario_username") or username,
                    az.get("agente_competente") or "AGENTE_OPERATIVO",
                ),
            )
        conn.commit()
        return verbale_id


def lista_verbali(username: str | None = None, is_admin: bool = False) -> list[dict]:
    """Return meeting minutes with their actions filtered by assignee (admins see all)."""
    with db_conn.get_connection() as conn:
        verbali_rows = conn.execute("SELECT * FROM verbali ORDER BY data_creazione DESC").fetchall()
        if not verbali_rows:
            return []

        if is_admin or not username:
            azioni_rows = conn.execute("SELECT * FROM verbali_azioni ORDER BY id ASC").fetchall()
        else:
            azioni_rows = conn.execute(
                "SELECT * FROM verbali_azioni WHERE assegnatario_username = ? ORDER BY id ASC",
                (username,),
            ).fetchall()

        azioni_per_verbale: dict[int, list[dict]] = {}
        for row in azioni_rows:
            action_dict = {**dict(row), "payload": json.loads(row["payload_json"])}
            azioni_per_verbale.setdefault(int(row["verbale_id"]), []).append(action_dict)

        risultato: list[dict] = []
        for v in verbali_rows:
            v_dict = dict(v)
            azioni = azioni_per_verbale.get(int(v_dict["id"]), [])
            if not is_admin and username and not azioni:
                continue
            v_dict["azioni"] = azioni
            risultato.append(v_dict)
        return risultato


def ottieni_azione_verbale(azione_id: int) -> Optional[dict]:
    with db_conn.get_connection() as conn:
        row = conn.execute("SELECT * FROM verbali_azioni WHERE id = ?", (azione_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["payload"] = json.loads(d["payload_json"])
        return d


def aggiorna_stato_azione_verbale(
    azione_id: int, stato: str, esito: str, eseguito_da: str | None = None
) -> bool:
    with db_conn.get_connection() as conn:
        cur = conn.execute(
            """
            UPDATE verbali_azioni
            SET stato = ?, esito = ?, eseguito_da = ?, data_esecuzione = datetime('now', 'localtime')
            WHERE id = ?
            """,
            (stato, esito, eseguito_da, azione_id),
        )
        conn.commit()
        return cur.rowcount > 0


def aggiorna_azione_verbale(
    azione_id: int, descrizione: str | None = None, payload: dict | None = None
) -> bool:
    """Aggiorna descrizione/payload di un'azione e la riporta in DA_CONFERMARE."""
    with db_conn.get_connection() as conn:
        row = conn.execute(
            "SELECT descrizione, payload_json FROM verbali_azioni WHERE id = ?",
            (azione_id,),
        ).fetchone()
        if not row:
            return False

        nuova_desc = descrizione if descrizione is not None else row["descrizione"]
        nuovo_payload = json.dumps(payload, ensure_ascii=False) if payload is not None else row["payload_json"]
        cur = conn.execute(
            """
            UPDATE verbali_azioni
            SET descrizione = ?, payload_json = ?, stato = 'DA_CONFERMARE', esito = NULL
            WHERE id = ?
            """,
            (nuova_desc, nuovo_payload, azione_id),
        )
        conn.commit()
        return cur.rowcount > 0


def elimina_verbale(verbale_id: int) -> bool:
    with db_conn.get_connection() as conn:
        conn.execute("DELETE FROM verbali_azioni WHERE verbale_id = ?", (verbale_id,))
        cur = conn.execute("DELETE FROM verbali WHERE id = ?", (verbale_id,))
        conn.commit()
        return cur.rowcount > 0