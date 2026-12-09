from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, Optional

from src.core.auth import CurrentUser
from src.core.database import aggiorna_profilo_crm, registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import execute_with_policy
from src.core.security_guard import ispeziona_output_dlp

DirezioneFattura = Literal["ENTRATA", "USCITA"]

DB_FATTURE_PATH = Path(__file__).resolve().parents[2] / "fatture.db"
_BILLING_POLICY = PolicyEngine()

DATI_AZIENDALI = {
    "ragione_sociale": "SupervisorHQ S.r.l.",
    "partita_iva": "IT12345678901",
    "codice_sdi": "M5UXCR1",
    "banca": "Intesa Sanpaolo",
    "iban": "IT60X0542811101000000123456",
}


def _normalizza_direzione(direzione: str | None) -> DirezioneFattura:
    val = (direzione or "USCITA").strip().upper()
    if val in {"ENTRATA", "PASSIVA", "ACQUISTO", "FORNITORE", "IN"}:
        return "ENTRATA"
    return "USCITA"


def _connetti_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FATTURE_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000;")
    _assicura_tabella_fatture(conn)
    return conn


def _assicura_tabella_fatture(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fatture (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            numero_fattura TEXT UNIQUE NOT NULL,
            importo REAL NOT NULL,
            stato TEXT NOT NULL DEFAULT 'DA_PAGARE',
            direzione TEXT NOT NULL DEFAULT 'USCITA',
            email_cliente TEXT,
            creato_da TEXT,
            descrizione TEXT,
            data_emissione TEXT,
            data_scadenza TEXT
        )
        """
    )
    colonne = {r[1] for r in conn.execute("PRAGMA table_info(fatture)").fetchall()}
    for col_name, col_def in (
        ("direzione", "TEXT NOT NULL DEFAULT 'USCITA'"),
        ("email_cliente", "TEXT"),
        ("creato_da", "TEXT"),
        ("descrizione", "TEXT"),
        ("data_emissione", "TEXT"),
        ("data_scadenza", "TEXT"),
    ):
        if col_name not in colonne:
            conn.execute(f"ALTER TABLE fatture ADD COLUMN {col_name} {col_def}")
    conn.commit()


def ottieni_dati_bonifico(numero_fattura: str | None = None) -> str:
    """Restituisce le coordinate bancarie e fiscali ufficiali dell'azienda."""
    causale = f"Saldo fattura {numero_fattura}" if numero_fattura else "Saldo fattura [indicare numero fattura]"
    return (
        f"Intestatario: {DATI_AZIENDALI['ragione_sociale']}\n"
        f"P.IVA: {DATI_AZIENDALI['partita_iva']} | Codice SDI: {DATI_AZIENDALI['codice_sdi']}\n"
        f"Banca: {DATI_AZIENDALI['banca']}\n"
        f"IBAN: {DATI_AZIENDALI['iban']}\n"
        f"Causale consigliata: {causale}"
    )


def cerca_fattura(numero_fattura: str) -> dict | None:
    """Cerca una singola fattura per numero documento (case-insensitive)."""
    conn = _connetti_db()
    try:
        row = conn.execute(
            """
            SELECT numero_fattura, importo, stato, direzione, email_cliente,
                   creato_da, descrizione, data_emissione, data_scadenza
            FROM fatture
            WHERE LOWER(numero_fattura) = LOWER(?)
            """,
            (numero_fattura.strip(),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def lista_fatture_per_stato(
    stato: str | None = None,
    direzione: str | None = None,
    email_richiedente: str | None = None,
) -> list[dict]:
    """
    Restituisce le fatture filtrabili per stato (`PAGATA`/`DA_PAGARE`),
    direzione (`ENTRATA`/`USCITA`) e/o email/richiedente (`email_cliente` o `creato_da`).
    """
    conn = _connetti_db()
    try:
        condizioni: list[str] = []
        parametri: list[object] = []

        if stato:
            condizioni.append("UPPER(stato) = UPPER(?)")
            parametri.append(stato.strip())

        if direzione:
            condizioni.append("UPPER(COALESCE(direzione, 'USCITA')) = UPPER(?)")
            parametri.append(_normalizza_direzione(direzione))

        if email_richiedente:
            req_clean = email_richiedente.strip().lower()
            condizioni.append("(LOWER(COALESCE(email_cliente, '')) = ? OR LOWER(COALESCE(creato_da, '')) = ?)")
            parametri.extend([req_clean, req_clean])

        where_sql = f"WHERE {' AND '.join(condizioni)}" if condizioni else ""
        rows = conn.execute(
            f"""
            SELECT numero_fattura, importo, stato,
                   COALESCE(direzione, 'USCITA') AS direzione,
                   email_cliente, creato_da, descrizione, data_emissione, data_scadenza
            FROM fatture
            {where_sql}
            ORDER BY numero_fattura DESC
            """,
            parametri,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def emetti_nuova_fattura(
    importo: float,
    email_cliente: str | None = None,
    direzione: str = "USCITA",
    creato_da: str | None = None,
    descrizione: str | None = None,
    numero_fattura: str | None = None,
) -> dict:
    """
    Registra una nuova fattura `USCITA` (attiva verso cliente, prefisso FA-) o
    `ENTRATA` (passiva da fornitore, prefisso FP-) agganciata al richiedente.
    """
    importo_val = round(float(importo), 2)
    if importo_val <= 0:
        raise ValueError("L'importo della fattura deve essere maggiore di zero.")

    dir_norm = _normalizza_direzione(direzione)
    richiedente_clean = (email_cliente or creato_da or "").strip() or None
    autore_clean = (creato_da or email_cliente or "sistema").strip()
    desc_clean = (descrizione or "").strip() or (
        "Fattura attiva emessa verso cliente" if dir_norm == "USCITA" else "Fattura passiva ricevuta da fornitore"
    )

    oggi = datetime.now()
    data_emissione = oggi.strftime("%Y-%m-%d")
    data_scadenza = (oggi + timedelta(days=30)).strftime("%Y-%m-%d")
    anno = oggi.year
    prefisso = "FA" if dir_norm == "USCITA" else "FP"

    conn = _connetti_db()
    try:
        if numero_fattura and numero_fattura.strip():
            numero = numero_fattura.strip()
        else:
            count = conn.execute(
                "SELECT COUNT(*) FROM fatture WHERE UPPER(COALESCE(direzione, 'USCITA')) = ?",
                (dir_norm,),
            ).fetchone()[0]
            numero = f"{prefisso}-{anno}/{count + 1:03d}"
            while conn.execute("SELECT 1 FROM fatture WHERE numero_fattura = ?", (numero,)).fetchone():
                count += 1
                numero = f"{prefisso}-{anno}/{count + 1:03d}"

        conn.execute(
            """
            INSERT INTO fatture
                (numero_fattura, importo, stato, direzione, email_cliente, creato_da,
                 descrizione, data_emissione, data_scadenza)
            VALUES (?, ?, 'DA_PAGARE', ?, ?, ?, ?, ?, ?)
            """,
            (
                numero,
                importo_val,
                dir_norm,
                richiedente_clean,
                autore_clean,
                desc_clean,
                data_emissione,
                data_scadenza,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    if richiedente_clean and "@" in richiedente_clean and dir_norm == "USCITA":
        try:
            aggiorna_profilo_crm(
                email_cliente=richiedente_clean,
                nota_aggiuntiva=f"Emessa fattura {numero} (€ {importo_val:.2f}) - {desc_clean}",
            )
        except Exception:
            pass

    return {
        "numero_fattura": numero,
        "importo": importo_val,
        "stato": "DA_PAGARE",
        "direzione": dir_norm,
        "email_cliente": richiedente_clean,
        "creato_da": autore_clean,
        "descrizione": desc_clean,
        "data_emissione": data_emissione,
        "data_scadenza": data_scadenza,
    }


def registra_pagamento_fattura(numero_fattura: str, importo_pagato: float) -> str:
    """Verifica l'importo e registra il saldo (incasso per USCITA / pagamento per ENTRATA)."""
    fattura = cerca_fattura(numero_fattura)
    if not fattura:
        return f"NON_TROVATA: Nessuna fattura trovata con numero '{numero_fattura}'."

    if (fattura["stato"] or "").upper() == "PAGATA":
        return f"GIA_PAGATA: La fattura {fattura['numero_fattura']} risulta già saldata."

    importo_atteso = round(float(fattura["importo"]), 2)
    importo_versato = round(float(importo_pagato), 2)
    dir_norm = _normalizza_direzione(fattura.get("direzione"))

    if importo_versato < importo_atteso:
        differenza = round(importo_atteso - importo_versato, 2)
        return (
            f"IMPORTO_INSUFFICIENTE: La fattura {fattura['numero_fattura']} ({dir_norm}) ha un importo di € {importo_atteso:.2f}, "
            f"ma risultano versati € {importo_versato:.2f} (mancano € {differenza:.2f})."
        )

    conn = _connetti_db()
    try:
        conn.execute(
            "UPDATE fatture SET stato = 'PAGATA' WHERE LOWER(numero_fattura) = LOWER(?)",
            (fattura["numero_fattura"],),
        )
        conn.commit()
        verbo = "Incasso" if dir_norm == "USCITA" else "Pagamento passivo"
        return (
            f"SALDATA: {verbo} di € {importo_versato:.2f} registrato per {fattura['email_cliente'] or 'richiedente n/d'}. "
            f"La fattura {fattura['numero_fattura']} ({dir_norm}) è ora PAGATA."
        )
    finally:
        conn.close()


# ==========================================
# COMPATIBILITÀ PER ROUTER & DASHBOARD
# ==========================================
def ottieni_tutte_le_fatture(
    direzione: str | None = None,
    email_richiedente: str | None = None,
) -> list[dict]:
    """Restituisce le fatture con filtri opzionali su direzione (`ENTRATA`/`USCITA`) e richiedente."""
    return lista_fatture_per_stato(stato=None, direzione=direzione, email_richiedente=email_richiedente)


def crea_nuova_fattura(
    importo: float,
    email_cliente: str | None = None,
    direzione: str = "USCITA",
    creato_da: str | None = None,
    descrizione: str | None = None,
) -> str:
    """Wrapper usato dai router: restituisce il numero fattura generato."""
    nuova = emetti_nuova_fattura(
        importo=importo,
        email_cliente=email_cliente,
        direzione=direzione,
        creato_da=creato_da,
        descrizione=descrizione,
    )
    return nuova["numero_fattura"]


def gestisci_pagamento(numero_fattura: str, importo_pagato: str | float) -> str:
    """Wrapper usato dai router: converte l'importo da stringa (es. '500,00') a float."""
    valore_pulito = str(importo_pagato).replace("€", "").replace(" ", "").replace(",", ".")
    return registra_pagamento_fattura(numero_fattura, float(valore_pulito))


def aggiorna_fattura(
    numero_fattura: str,
    importo: float | None = None,
    stato: str | None = None,
    direzione: str | None = None,
    email_cliente: str | None = None,
) -> bool:
    """Aggiorna importo, stato, direzione e/o richiedente di una fattura esistente."""
    campi: list[str] = []
    valori: list[object] = []

    if importo is not None:
        importo_val = round(float(importo), 2)
        if importo_val <= 0:
            raise ValueError("L'importo deve essere maggiore di zero.")
        campi.append("importo = ?")
        valori.append(importo_val)

    if stato is not None:
        stato_norm = stato.strip().upper()
        if stato_norm not in {"PAGATA", "DA_PAGARE"}:
            raise ValueError("Stato non valido. Usa 'PAGATA' o 'DA_PAGARE'.")
        campi.append("stato = ?")
        valori.append(stato_norm)

    if direzione is not None:
        campi.append("direzione = ?")
        valori.append(_normalizza_direzione(direzione))

    if email_cliente is not None:
        campi.append("email_cliente = ?")
        valori.append(email_cliente.strip() or None)

    if not campi:
        return False

    valori.append(numero_fattura.strip())
    conn = _connetti_db()
    try:
        cur = conn.execute(
            f"UPDATE fatture SET {', '.join(campi)} WHERE LOWER(numero_fattura) = LOWER(?)",
            valori,
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def elimina_fattura(numero_fattura: str) -> bool:
    """Elimina una fattura da SQLite."""
    conn = _connetti_db()
    try:
        cur = conn.execute(
            "DELETE FROM fatture WHERE LOWER(numero_fattura) = LOWER(?)",
            (numero_fattura.strip(),),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ==========================================
# WRAPPER PROTETTI VIA POLICY ENGINE + PEP
# ==========================================
def _esegui_billing_protetto(
    *,
    user: CurrentUser,
    agent_name: str,
    tool_name: str,
    action_type: str,
    tool_fn,
    params: dict,
    approved: bool = False,
):
    dec = _BILLING_POLICY.evaluate(
        PolicyRequest(
            user=user,
            agent_name=agent_name,
            tool_name=tool_name,
            action_type=action_type,
            params=params,
            delegation_chain=[agent_name],
        )
    )
    eff_approved = True if dec.autonomy_level == AutonomyLevel.AUTO_EXECUTE else approved
    return execute_with_policy(
        engine=_BILLING_POLICY,
        user=user,
        agent_name=agent_name,
        tool_name=tool_name,
        action_type=action_type,
        tool_fn=tool_fn,
        params=params,
        approved=eff_approved,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )


def cerca_fattura_protetta(
    numero_fattura: str,
    *,
    user: CurrentUser,
    agent_name: str = "Contabilita",
) -> dict | None:
    return _esegui_billing_protetto(
        user=user,
        agent_name=agent_name,
        tool_name="docs_read",
        action_type="read",
        tool_fn=lambda num: cerca_fattura(num),
        params={"num": numero_fattura},
        approved=True,
    )


def emetti_nuova_fattura_protetta(
    importo: float,
    *,
    user: CurrentUser,
    agent_name: str = "Contabilita",
    email_cliente: str | None = None,
    direzione: str = "USCITA",
    descrizione: str | None = None,
    approved: bool = False,
) -> dict:
    richiedente = (email_cliente or user.username).strip()
    dir_norm = _normalizza_direzione(direzione)
    return _esegui_billing_protetto(
        user=user,
        agent_name=agent_name,
        tool_name="invoice_create_or_update",
        action_type="create",
        tool_fn=lambda **kw: emetti_nuova_fattura(
            importo=kw["importo"],
            email_cliente=kw["email_cliente"],
            direzione=kw["direzione"],
            creato_da=user.username,
            descrizione=kw.get("descrizione"),
        ),
        params={
            "importo": importo,
            "email_cliente": richiedente,
            "direzione": dir_norm,
            "descrizione": descrizione,
        },
        approved=approved,
    )


def registra_pagamento_fattura_protetta(
    numero_fattura: str,
    importo_pagato: float,
    *,
    user: CurrentUser,
    agent_name: str = "Contabilita",
    approved: bool = False,
) -> str:
    return _esegui_billing_protetto(
        user=user,
        agent_name=agent_name,
        tool_name="invoice_create_or_update",
        action_type="update",
        tool_fn=lambda **kw: registra_pagamento_fattura(kw["numero_fattura"], kw["importo_pagato"]),
        params={"numero_fattura": numero_fattura, "importo_pagato": importo_pagato, "importo": importo_pagato},
        approved=approved,
    )


def elimina_fattura_protetta(
    numero_fattura: str,
    *,
    user: CurrentUser,
    agent_name: str = "Contabilita",
    approved: bool = False,
) -> bool:
    return _esegui_billing_protetto(
        user=user,
        agent_name=agent_name,
        tool_name="record_delete",
        action_type="delete",
        tool_fn=lambda **kw: elimina_fattura(kw["numero_fattura"]),
        params={"numero_fattura": numero_fattura},
        approved=approved,
    )