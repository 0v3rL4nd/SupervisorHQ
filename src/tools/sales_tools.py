from __future__ import annotations

from pathlib import Path
import re
import secrets
import sqlite3

from src.core.auth import CurrentUser
from src.core.database import registra_evento_sicurezza
from src.core.policy_engine import AutonomyLevel, PolicyEngine, PolicyRequest
from src.core.policy_pep import execute_with_policy
from src.core.security_guard import ispeziona_output_dlp

DB_PATH = Path(__file__).resolve().parents[2] / "supervisorhq.db"
ALIQUOTA_IVA = 0.22
_SALES_POLICY = PolicyEngine()


def ottieni_catalogo_soluzioni() -> list[dict]:
    """Legge tutte le soluzioni attive dalla tabella 'soluzioni' di supervisorhq.db."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, titolo, descrizione, prezzo FROM soluzioni ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _estrai_prezzo_numerico(prezzo_str: str) -> float | None:
    """Estrae il valore numerico da stringhe come '€ 299 / mese' o '€ 1.200,00'."""
    if not prezzo_str:
        return None
    match = re.search(r"(\d[\d\.,]*)", prezzo_str)
    if not match:
        return None
    valore = match.group(1)
    if "," in valore and "." in valore:
        valore = valore.replace(".", "").replace(",", ".")
    elif "," in valore:
        valore = valore.replace(",", ".")
    try:
        return float(valore)
    except ValueError:
        return None


def cerca_soluzione(nome_richiesto: str) -> dict | None:
    """Cerca una soluzione nel catalogo per corrispondenza (case-insensitive)."""
    catalogo = ottieni_catalogo_soluzioni()
    target = (nome_richiesto or "").strip().lower()
    for sol in catalogo:
        if target in sol["titolo"].lower() or sol["titolo"].lower() in target:
            return sol
    return None


def calcola_preventivo(nome_soluzione: str, quantita: int = 1) -> dict:
    """Calcola in modo deterministico imponibile, sconto volume, IVA 22% e totale."""
    sol = cerca_soluzione(nome_soluzione)
    if not sol:
        return {"trovata": False, "errore": f"Soluzione '{nome_soluzione}' non presente a catalogo."}

    prezzo_unitario = _estrai_prezzo_numerico(sol["prezzo"])
    if prezzo_unitario is None:
        return {
            "trovata": True,
            "su_misura": True,
            "soluzione": sol["titolo"],
            "etichetta_prezzo": sol["prezzo"],
            "messaggio": f"La soluzione '{sol['titolo']}' ({sol['prezzo']}) richiede una quotazione personalizzata con un consulente.",
        }

    quantita = max(1, int(quantita))
    subtotale = prezzo_unitario * quantita

    if quantita >= 10:
        sconto_perc = 0.15
    elif quantita >= 5:
        sconto_perc = 0.10
    else:
        sconto_perc = 0.0

    importo_sconto = round(subtotale * sconto_perc, 2)
    imponibile = round(subtotale - importo_sconto, 2)
    iva = round(imponibile * ALIQUOTA_IVA, 2)
    totale = round(imponibile + iva, 2)

    return {
        "trovata": True,
        "su_misura": False,
        "soluzione": sol["titolo"],
        "quantita": quantita,
        "prezzo_unitario": prezzo_unitario,
        "sconto_perc": int(sconto_perc * 100),
        "importo_sconto": importo_sconto,
        "imponibile": imponibile,
        "iva": iva,
        "totale": totale,
    }


def genera_codici_licenza(quantita: int) -> list[str]:
    """Genera codici di attivazione univoci per l'ordine confermato."""
    codici = []
    for _ in range(max(1, int(quantita))):
        blocco1 = secrets.token_hex(2).upper()
        blocco2 = secrets.token_hex(2).upper()
        codici.append(f"SHQ-2026-{blocco1}-{blocco2}")
    return codici


def calcola_preventivo_protetto(
    nome_soluzione: str,
    quantita: int = 1,
    *,
    user: CurrentUser,
    agent_name: str = "Commerciale",
) -> dict:
    params = {"nome_soluzione": nome_soluzione, "quantita": quantita}
    dec = _SALES_POLICY.evaluate(
        PolicyRequest(
            user=user,
            agent_name=agent_name,
            tool_name="docs_read",
            action_type="read",
            params=params,
            delegation_chain=[agent_name],
        )
    )
    eff_approved = True if dec.autonomy_level == AutonomyLevel.AUTO_EXECUTE else False
    return execute_with_policy(
        engine=_SALES_POLICY,
        user=user,
        agent_name=agent_name,
        tool_name="docs_read",
        action_type="read",
        tool_fn=lambda **kw: calcola_preventivo(
            nome_soluzione=kw["nome_soluzione"],
            quantita=kw.get("quantita", 1),
        ),
        params=params,
        approved=eff_approved,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )


def genera_codici_licenza_protetta(
    quantita: int,
    *,
    user: CurrentUser,
    agent_name: str = "Commerciale",
    approved: bool = False,
) -> list[str]:
    params = {"quantita": quantita}
    dec = _SALES_POLICY.evaluate(
        PolicyRequest(
            user=user,
            agent_name=agent_name,
            tool_name="docs_write",
            action_type="create",
            params=params,
            delegation_chain=[agent_name],
        )
    )
    eff_approved = True if dec.autonomy_level == AutonomyLevel.AUTO_EXECUTE else approved
    return execute_with_policy(
        engine=_SALES_POLICY,
        user=user,
        agent_name=agent_name,
        tool_name="docs_write",
        action_type="create",
        tool_fn=lambda **kw: genera_codici_licenza(quantita=kw["quantita"]),
        params=params,
        approved=eff_approved,
        log_fn=registra_evento_sicurezza,
        dlp_fn=ispeziona_output_dlp,
    )