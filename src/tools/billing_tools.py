"""Invoice management, Italian amount parsing, and policy-enforced billing tool wrappers."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta
from typing import Literal

from src.core.auth import CurrentUser
from src.core.db import aggiorna_profilo_crm, ensure_fatture_table
from src.core.db import connection as db_conn
from src.tools._policy import run_protected_tool

DirezioneFattura = Literal["ATTIVA", "PASSIVA"]

DATI_AZIENDALI = {
    "ragione_sociale": "SupervisorHQ S.r.l.",
    "partita_iva": "IT12345678901",
    "codice_sdi": "M5UXCR1",
    "banca": "Intesa Sanpaolo",
    "iban": "IT60X0542811101000000123456",
}

_IT_THOUSANDS_ONLY_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")


def parse_italian_amount(raw: str | float | int) -> float:
    """Parse numeric amounts formatted in Italian or standard notation (e.g. '€ 1.200,50', '500,00', '1200.50')."""
    if isinstance(raw, (int, float)):
        return float(raw)

    cleaned = str(raw).replace("€", "").replace("EUR", "").replace(" ", "").strip()
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif _IT_THOUSANDS_ONLY_RE.match(cleaned):
        cleaned = cleaned.replace(".", "")

    return float(cleaned)


def _normalizza_direzione(direzione: str | None) -> DirezioneFattura:
    """
    Normalize invoice accounting type using unambiguous cash-flow semantics:
    - 'ATTIVA'  = Active customer invoice -> Cash INFLOW (+ / Ricavo / Entrata)
    - 'PASSIVA' = Passive supplier invoice -> Cash OUTFLOW (- / Costo / Uscita)
    """
    val = (direzione or "ATTIVA").strip().upper()
    if val in {"PASSIVA", "PASSIVO", "COSTO", "SPESA", "ACQUISTO", "FORNITORE", "DEBITO", "FP", "USCITA", "OUT", "-"}:
        return "PASSIVA"
    return "ATTIVA"


def _connetti_db() -> sqlite3.Connection:
    conn = db_conn.get_connection()
    ensure_fatture_table(conn)
    return conn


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
    tipo (`ATTIVA` = Entrata/Cliente, `PASSIVA` = Uscita/Fornitore) e/o email/controparte.
    """
    conn = _connetti_db()
    try:
        condizioni: list[str] = []
        parametri: list[object] = []

        if stato:
            condizioni.append("UPPER(stato) = UPPER(?)")
            parametri.append(stato.strip())

        if direzione:
            condizioni.append("UPPER(COALESCE(direzione, 'ATTIVA')) = UPPER(?)")
            parametri.append(_normalizza_direzione(direzione))

        if email_richiedente:
            req_clean = email_richiedente.strip().lower()
            condizioni.append("(LOWER(COALESCE(email_cliente, '')) = ? OR LOWER(COALESCE(creato_da, '')) = ?)")
            parametri.extend([req_clean, req_clean])

        where_sql = f"WHERE {' AND '.join(condizioni)}" if condizioni else ""
        rows = conn.execute(
            f"""
            SELECT numero_fattura, importo, stato,
                   COALESCE(direzione, 'ATTIVA') AS direzione,
                   email_cliente, creato_da, descrizione, data_emissione, data_scadenza
            FROM fatture
            {where_sql}
            ORDER BY id DESC, numero_fattura DESC
            """,
            parametri,
        ).fetchall()
        result: list[dict] = []
        for r in rows:
            item = dict(r)
            item["direzione"] = _normalizza_direzione(item.get("direzione"))
            item["flusso_cassa"] = "ENTRATA" if item["direzione"] == "ATTIVA" else "USCITA"
            item["importo_firmato"] = round(
                float(item["importo"]) if item["direzione"] == "ATTIVA" else -float(item["importo"]),
                2,
            )
            result.append(item)
        return result
    finally:
        conn.close()


def ottieni_tutte_le_fatture(
    direzione: str | None = None,
    email_richiedente: str | None = None,
    stato: str | None = None,
) -> list[dict]:
    """Return all invoices with optional type (`ATTIVA`/`PASSIVA`), status, and counterparty filters."""
    return lista_fatture_per_stato(stato=stato, direzione=direzione, email_richiedente=email_richiedente)


def calcola_bilancio_fatture() -> dict:
    """
    Compute the exact company balance & cash-flow summary across all invoices:
    - Realized cash balance (`saldo_cassa_netto`) = Paid Active (Inflows) - Paid Passive (Outflows)
    - Projected balance (`saldo_previsionale`) = Total Active - Total Passive
    """
    tutte = ottieni_tutte_le_fatture()

    entrate_incassate = 0.0
    entrate_da_incassare = 0.0
    uscite_pagate = 0.0
    uscite_da_pagare = 0.0
    n_attive_pagate = 0
    n_attive_aperte = 0
    n_passive_pagate = 0
    n_passive_aperte = 0

    for f in tutte:
        imp = round(float(f.get("importo") or 0.0), 2)
        pagata = (f.get("stato") or "").strip().upper() == "PAGATA"
        is_attiva = _normalizza_direzione(f.get("direzione")) == "ATTIVA"

        if is_attiva:
            if pagata:
                entrate_incassate += imp
                n_attive_pagate += 1
            else:
                entrate_da_incassare += imp
                n_attive_aperte += 1
        else:
            if pagata:
                uscite_pagate += imp
                n_passive_pagate += 1
            else:
                uscite_da_pagare += imp
                n_passive_aperte += 1

    entrate_incassate = round(entrate_incassate, 2)
    entrate_da_incassare = round(entrate_da_incassare, 2)
    entrate_totali = round(entrate_incassate + entrate_da_incassare, 2)

    uscite_pagate = round(uscite_pagate, 2)
    uscite_da_pagare = round(uscite_da_pagare, 2)
    uscite_totali = round(uscite_pagate + uscite_da_pagare, 2)

    saldo_cassa_netto = round(entrate_incassate - uscite_pagate, 2)
    saldo_previsionale = round(entrate_totali - uscite_totali, 2)
    tasso_incasso_pct = round((entrate_incassate / entrate_totali) * 100) if entrate_totali > 0 else 0
    tasso_pagamenti_pct = round((uscite_pagate / uscite_totali) * 100) if uscite_totali > 0 else 0

    return {
        "entrate_incassate": entrate_incassate,
        "entrate_da_incassare": entrate_da_incassare,
        "entrate_totali": entrate_totali,
        "uscite_pagate": uscite_pagate,
        "uscite_da_pagare": uscite_da_pagare,
        "uscite_totali": uscite_totali,
        "saldo_cassa_netto": saldo_cassa_netto,
        "saldo_previsionale": saldo_previsionale,
        "tasso_incasso_pct": tasso_incasso_pct,
        "tasso_pagamenti_pct": tasso_pagamenti_pct,
        "n_attive_pagate": n_attive_pagate,
        "n_attive_aperte": n_attive_aperte,
        "n_passive_pagate": n_passive_pagate,
        "n_passive_aperte": n_passive_aperte,
        "totale_fatture": len(tutte),
    }


def emetti_nuova_fattura(
    importo: float,
    email_cliente: str | None = None,
    direzione: str = "ATTIVA",
    creato_da: str | None = None,
    descrizione: str | None = None,
    numero_fattura: str | None = None,
) -> dict:
    """
    Registra una nuova fattura `ATTIVA` (entrata di cassa / cliente, prefisso FA-) o
    `PASSIVA` (uscita di cassa / fornitore, prefisso FP-).
    """
    importo_val = round(float(importo), 2)
    if importo_val <= 0:
        raise ValueError("L'importo della fattura deve essere maggiore di zero.")

    dir_norm = _normalizza_direzione(direzione)
    richiedente_clean = (email_cliente or creato_da or "").strip() or None
    autore_clean = (creato_da or email_cliente or "sistema").strip()
    desc_clean = (descrizione or "").strip() or (
        "Fattura attiva (entrata da cliente)" if dir_norm == "ATTIVA" else "Fattura passiva (spesa/fornitore)"
    )

    oggi = datetime.now()
    data_emissione = oggi.strftime("%Y-%m-%d")
    data_scadenza = (oggi + timedelta(days=30)).strftime("%Y-%m-%d")
    anno = oggi.year
    prefisso = "FA" if dir_norm == "ATTIVA" else "FP"

    conn = _connetti_db()
    try:
        if numero_fattura and numero_fattura.strip():
            numero = numero_fattura.strip()
        else:
            count = conn.execute(
                "SELECT COUNT(*) FROM fatture WHERE UPPER(COALESCE(direzione, 'ATTIVA')) = ?",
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

    if richiedente_clean and "@" in richiedente_clean and dir_norm == "ATTIVA":
        try:
            aggiorna_profilo_crm(
                email_cliente=richiedente_clean,
                nota_aggiuntiva=f"Emessa fattura attiva {numero} (+€ {importo_val:.2f}) - {desc_clean}",
            )
        except Exception:
            pass

    return {
        "numero_fattura": numero,
        "importo": importo_val,
        "stato": "DA_PAGARE",
        "direzione": dir_norm,
        "flusso_cassa": "ENTRATA" if dir_norm == "ATTIVA" else "USCITA",
        "email_cliente": richiedente_clean,
        "creato_da": autore_clean,
        "descrizione": desc_clean,
        "data_emissione": data_emissione,
        "data_scadenza": data_scadenza,
    }


def crea_nuova_fattura(
    importo: float,
    email_cliente: str | None = None,
    direzione: str = "ATTIVA",
    creato_da: str | None = None,
    descrizione: str | None = None,
) -> str:
    """Create a new invoice and return its generated invoice number."""
    return emetti_nuova_fattura(
        importo=importo,
        email_cliente=email_cliente,
        direzione=direzione,
        creato_da=creato_da,
        descrizione=descrizione,
    )["numero_fattura"]


def registra_pagamento_fattura(numero_fattura: str, importo_pagato: float) -> str:
    """Verifica l'importo e registra il saldo (incasso per ATTIVA / pagamento per PASSIVA)."""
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
        verbo = "Incasso (Entrata +)" if dir_norm == "ATTIVA" else "Pagamento fornitore (Uscita -)"
        return (
            f"SALDATA: {verbo} di € {importo_versato:.2f} registrato per {fattura['email_cliente'] or 'controparte n/d'}. "
            f"La fattura {fattura['numero_fattura']} ({dir_norm}) è ora PAGATA."
        )
    finally:
        conn.close()


def gestisci_pagamento(numero_fattura: str, importo_pagato: str | float) -> str:
    """Parse Italian/standard formatted amount strings (e.g. '1.200,00') and settle the invoice."""
    return registra_pagamento_fattura(numero_fattura, parse_italian_amount(importo_pagato))


def aggiorna_fattura(
    numero_fattura: str,
    importo: float | None = None,
    stato: str | None = None,
    direzione: str | None = None,
    email_cliente: str | None = None,
    descrizione: str | None = None,
) -> bool:
    """Aggiorna importo, stato, tipo (ATTIVA/PASSIVA), controparte e/o descrizione di una fattura."""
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
        if stato_norm in {"INCASSATA", "SALDATA"}:
            stato_norm = "PAGATA"
        elif stato_norm in {"DA_INCASSARE", "APERTA"}:
            stato_norm = "DA_PAGARE"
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

    if descrizione is not None:
        campi.append("descrizione = ?")
        valori.append(descrizione.strip() or None)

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


def cerca_fattura_protetta(
    numero_fattura: str,
    *,
    user: CurrentUser,
    agent_name: str = "Contabilita",
) -> dict | None:
    return run_protected_tool(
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
    direzione: str = "ATTIVA",
    descrizione: str | None = None,
    approved: bool = False,
) -> dict:
    richiedente = (email_cliente or user.username).strip()
    dir_norm = _normalizza_direzione(direzione)
    return run_protected_tool(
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
    return run_protected_tool(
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
    return run_protected_tool(
        user=user,
        agent_name=agent_name,
        tool_name="record_delete",
        action_type="delete",
        tool_fn=lambda **kw: elimina_fattura(kw["numero_fattura"]),
        params={"numero_fattura": numero_fattura},
        approved=approved,
    )