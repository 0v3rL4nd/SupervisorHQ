"""Support ticket persistence and policy-enforced tool wrappers."""

from __future__ import annotations

from datetime import datetime

from src.core.auth import CurrentUser
from src.core.db import (
    ensure_ticket_table,
    get_ticket_by_code,
    lista_tutti_ticket as _lista_tutti_ticket_repo,
)
from src.core.db import connection as db_conn
from src.tools._policy import run_protected_tool


def inizializza_tabella_ticket() -> None:
    """Ensure the `ticket` table exists in the unified SQLite database."""
    with db_conn.get_connection() as conn:
        ensure_ticket_table(conn)
        conn.commit()


def apri_ticket(email_cliente: str, problema: str, priorita: str = "MEDIA") -> dict:
    """Crea un nuovo ticket di assistenza con codice progressivo univoco TK-ANNO-NNN."""
    anno = datetime.now().year
    data_ora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    priorita_norm = priorita.upper() if priorita.upper() in ("BASSA", "MEDIA", "ALTA", "CRITICA") else "MEDIA"

    with db_conn.get_connection() as conn:
        ensure_ticket_table(conn)
        seq = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM ticket").fetchone()[0]) + 1
        codice = f"TK-{anno}-{seq:03d}"
        while conn.execute("SELECT 1 FROM ticket WHERE codice_ticket = ?", (codice,)).fetchone():
            seq += 1
            codice = f"TK-{anno}-{seq:03d}"

        conn.execute(
            """
            INSERT INTO ticket (codice_ticket, email_cliente, problema, priorita, stato, data_creazione)
            VALUES (?, ?, ?, ?, 'APERTO', ?)
            """,
            (codice, email_cliente, problema.strip(), priorita_norm, data_ora),
        )
        conn.commit()
        return {
            "codice_ticket": codice,
            "priorita": priorita_norm,
            "stato": "APERTO",
            "data_creazione": data_ora,
        }


def cerca_ticket(codice_ticket: str) -> dict | None:
    """Cerca un ticket per codice (es. TK-2026-001)."""
    return get_ticket_by_code(codice_ticket)


def lista_ticket_cliente(email_cliente: str) -> list[dict]:
    """Restituisce tutti i ticket associati a una specifica email cliente."""
    with db_conn.get_connection() as conn:
        rows = conn.execute(
            "SELECT codice_ticket, problema, priorita, stato, data_creazione "
            "FROM ticket WHERE LOWER(email_cliente) = LOWER(?) ORDER BY id DESC",
            (email_cliente.strip(),),
        ).fetchall()
        return [dict(r) for r in rows]


def lista_tutti_ticket() -> list[dict]:
    """Restituisce tutti i ticket presenti nel database, dal più recente al più vecchio."""
    return _lista_tutti_ticket_repo()


def aggiorna_stato_ticket(codice_ticket: str, nuovo_stato: str) -> bool:
    """Aggiorna lo stato di un ticket (APERTO, IN_LAVORAZIONE, CHIUSO)."""
    stati_validi = ("APERTO", "IN_LAVORAZIONE", "CHIUSO")
    stato_norm = nuovo_stato.strip().upper()
    if stato_norm not in stati_validi:
        raise ValueError(f"Stato non valido. Usa uno tra: {', '.join(stati_validi)}")

    with db_conn.get_connection() as conn:
        cur = conn.execute(
            "UPDATE ticket SET stato = ? WHERE UPPER(codice_ticket) = UPPER(?)",
            (stato_norm, codice_ticket.strip()),
        )
        conn.commit()
        return cur.rowcount > 0


def aggiorna_ticket(
    codice_ticket: str,
    problema: str | None = None,
    priorita: str | None = None,
    stato: str | None = None,
    email_cliente: str | None = None,
) -> bool:
    """Aggiorna uno o più campi di un ticket esistente."""
    campi = []
    valori = []

    if email_cliente is not None and email_cliente.strip():
        em = email_cliente.strip().lower()
        if "@" not in em:
            raise ValueError("Indirizzo email cliente non valido.")
        campi.append("email_cliente = ?")
        valori.append(em)

    if problema is not None and problema.strip():
        campi.append("problema = ?")
        valori.append(problema.strip())

    if priorita is not None:
        prio_norm = priorita.strip().upper()
        if prio_norm not in {"BASSA", "MEDIA", "ALTA", "CRITICA"}:
            raise ValueError("Priorità non valida. Usa BASSA, MEDIA, ALTA o CRITICA.")
        campi.append("priorita = ?")
        valori.append(prio_norm)

    if stato is not None:
        stato_norm = stato.strip().upper()
        if stato_norm not in {"APERTO", "IN_LAVORAZIONE", "CHIUSO"}:
            raise ValueError("Stato non valido. Usa APERTO, IN_LAVORAZIONE o CHIUSO.")
        campi.append("stato = ?")
        valori.append(stato_norm)

    if not campi:
        return False

    valori.append(codice_ticket.strip())
    with db_conn.get_connection() as conn:
        cur = conn.execute(
            f"UPDATE ticket SET {', '.join(campi)} WHERE LOWER(codice_ticket) = LOWER(?)",
            valori,
        )
        conn.commit()
        return cur.rowcount > 0


def elimina_ticket(codice_ticket: str) -> bool:
    """Elimina un ticket da SQLite."""
    with db_conn.get_connection() as conn:
        cur = conn.execute(
            "DELETE FROM ticket WHERE LOWER(codice_ticket) = LOWER(?)",
            (codice_ticket.strip(),),
        )
        conn.commit()
        return cur.rowcount > 0


def apri_ticket_protetto(
    email_cliente: str,
    problema: str,
    priorita: str = "MEDIA",
    *,
    user: CurrentUser,
    agent_name: str = "Supporto",
    approved: bool = False,
) -> dict:
    """Open a support ticket governed by the `ticket_create` policy rule."""
    params = {"email_cliente": email_cliente, "problema": problema, "priorita": priorita}
    return run_protected_tool(
        user=user,
        agent_name=agent_name,
        tool_name="ticket_create",
        action_type="create",
        tool_fn=lambda **kw: apri_ticket(
            email_cliente=kw["email_cliente"],
            problema=kw["problema"],
            priorita=kw.get("priorita", "MEDIA"),
        ),
        params=params,
        approved=approved,
    )


def aggiorna_ticket_protetto(
    codice_ticket: str,
    problema: str | None = None,
    priorita: str | None = None,
    stato: str | None = None,
    *,
    user: CurrentUser,
    agent_name: str = "Supporto",
    approved: bool = False,
) -> bool:
    """Update a support ticket governed by the `ticket_update` policy rule."""
    params = {
        "codice_ticket": codice_ticket,
        "problema": problema,
        "priorita": priorita,
        "stato": stato,
    }
    return run_protected_tool(
        user=user,
        agent_name=agent_name,
        tool_name="ticket_update",
        action_type="update",
        tool_fn=lambda **kw: aggiorna_ticket(
            codice_ticket=kw["codice_ticket"],
            problema=kw.get("problema"),
            priorita=kw.get("priorita"),
            stato=kw.get("stato"),
        ),
        params=params,
        approved=approved,
    )


def elimina_ticket_protetto(
    codice_ticket: str,
    *,
    user: CurrentUser,
    agent_name: str = "minutes_agent",
    approved: bool = False,
) -> bool:
    """Delete a support ticket governed by the `record_delete` policy rule."""
    return run_protected_tool(
        user=user,
        agent_name=agent_name,
        tool_name="record_delete",
        action_type="delete",
        tool_fn=lambda **kw: elimina_ticket(codice_ticket=kw["codice_ticket"]),
        params={"codice_ticket": codice_ticket},
        approved=approved,
    )