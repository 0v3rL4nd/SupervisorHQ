"""Catalog pricing, deterministic quote calculation, and license key generation tools."""

from __future__ import annotations

from datetime import datetime
import re
import secrets

from src.core.auth import CurrentUser
from src.core.db import ottieni_tutte_le_soluzioni
from src.tools._policy import run_protected_tool

ALIQUOTA_IVA = 0.22


def ottieni_catalogo_soluzioni() -> list[dict]:
    """Read active catalog solutions from the unified SQLite database."""
    return [
        {
            "id": row["id"],
            "titolo": row["titolo"],
            "descrizione": row["descrizione"],
            "prezzo": row["prezzo"],
        }
        for row in ottieni_tutte_le_soluzioni()
    ]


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
    """Generate unique activation license keys using the current year."""
    anno = datetime.now().year
    codici = []
    for _ in range(max(1, int(quantita))):
        blocco1 = secrets.token_hex(2).upper()
        blocco2 = secrets.token_hex(2).upper()
        codici.append(f"SHQ-{anno}-{blocco1}-{blocco2}")
    return codici


def calcola_preventivo_protetto(
    nome_soluzione: str,
    quantita: int = 1,
    *,
    user: CurrentUser,
    agent_name: str = "Commerciale",
) -> dict:
    return run_protected_tool(
        user=user,
        agent_name=agent_name,
        tool_name="docs_read",
        action_type="read",
        tool_fn=lambda **kw: calcola_preventivo(
            nome_soluzione=kw["nome_soluzione"],
            quantita=kw.get("quantita", 1),
        ),
        params={"nome_soluzione": nome_soluzione, "quantita": quantita},
        approved=False,
    )


def genera_codici_licenza_protetta(
    quantita: int,
    *,
    user: CurrentUser,
    agent_name: str = "Commerciale",
    approved: bool = False,
) -> list[str]:
    return run_protected_tool(
        user=user,
        agent_name=agent_name,
        tool_name="docs_write",
        action_type="create",
        tool_fn=lambda **kw: genera_codici_licenza(quantita=kw["quantita"]),
        params={"quantita": quantita},
        approved=approved,
    )