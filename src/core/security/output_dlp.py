from __future__ import annotations

import re
from typing import Any

from src.core.database import lista_policy_rules_db, registra_evento_sicurezza

_DLP_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "Token JWT",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[TOKEN_JWT_REDATTO]",
    ),
    (
        "ENV_SECRET_ASSIGNMENT",
        re.compile(
            r"\b([A-Z0-9_]*(?:SECRET|PASSWORD|PASSWD|TOKEN|API_KEY|PRIVATE_KEY)[A-Z0-9_]*)\s*=\s*([^\s\"'`;,]{6,})",
            re.IGNORECASE,
        ),
        r"\1=[SEGRETO_ENV_REDATTO]",
    ),
    (
        "Chiave API / Segreto",
        re.compile(r"\b(sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{35}|chiave_super_segreta_supervisorhq_2026)\b"),
        "[SEGRETO_REDATTO]",
    ),
    (
        "Hash Password PBKDF2",
        re.compile(r"\b[0-9a-f]{32}\$[0-9a-f]{64}\b", re.IGNORECASE),
        "[HASH_PASSWORD_REDATTO]",
    ),
    (
        "IBAN Italiano",
        re.compile(r"\bIT\d{2}\s?[A-Z]\s?\d{5}\s?\d{5}\s?[0-9A-Z]{12}\b", re.IGNORECASE),
        "[IBAN_REDATTO]",
    ),
    (
        "Codice Fiscale",
        re.compile(r"\b[A-Z]{6}\d{2}[A-Z]\d{2}[A-Z]\d{3}[A-Z]\b", re.IGNORECASE),
        "[CF_REDATTO]",
    ),
]


def ispeziona_output_dlp(testo: str, destinatario: str = "") -> dict[str, Any]:
    """
    Ispeziona e oscura eventuali dati sensibili o segreti tecnici prima di restituire
    l'output all'utente o al portale clienti.
    """
    originale = testo or ""
    redatto = originale
    violazioni: list[str] = []

    for nome_regola, pattern, placeholder in _DLP_RULES:
        if pattern.search(redatto):
            violazioni.append(nome_regola)
            redatto = pattern.sub(placeholder, redatto)

    if violazioni:
        registra_evento_sicurezza(
            modulo="OUTPUT_DLP",
            livello_rischio="ALTO",
            azione="DLP_REDACTED",
            dettaglio=f"Oscurate categorie sensibili in uscita: {', '.join(violazioni)}.",
            utente_o_mittente=destinatario or "output",
            contesto="dlp_filter",
        )
        return {
            "sicuro": False,
            "testo_redatto": redatto,
            "violazioni": violazioni,
        }

    return {
        "sicuro": True,
        "testo_redatto": originale,
        "violazioni": [],
    }


def _soglia_fattura_corrente() -> float:
    """Legge la soglia dinamica da `policy_rules` se presente, con fallback a 1000.0 EUR."""
    try:
        for r in lista_policy_rules_db():
            if r.get("tool_name") == "invoice_create_or_update" and r.get("max_auto_amount") is not None:
                return float(r["max_auto_amount"])
    except Exception:
        pass
    return 1000.0


def calcola_rischio_azione(tipo: str, payload: dict | None = None) -> dict[str, Any]:
    """
    Calcola il livello di rischio operativo di un'azione HITL estratta da un verbale
    e stabilisce se è obbligatoria la doppia conferma motivata.
    """
    tp = (tipo or "").strip().upper()
    p = payload or {}
    motivi: list[str] = []
    livello = "BASSO"
    richiede_doppia = False

    if tp == "FATTURA":
        op = str(p.get("azione") or "EMETTI").upper()
        importo = float(p.get("importo") or 0.0)
        soglia = _soglia_fattura_corrente()
        if op == "ELIMINA":
            livello = "ALTO"
            richiede_doppia = True
            motivi.append("Eliminazione permanente di un documento contabile.")
        elif importo > soglia:
            livello = "ALTO"
            richiede_doppia = True
            motivi.append(f"Importo ({importo:.2f} €) superiore alla soglia di {soglia:.2f} €.")
        else:
            livello = "MEDIO"
            motivi.append("Operazione contabile entro la soglia standard.")

    elif tp == "CATALOGO":
        op = str(p.get("azione") or "CREA").upper()
        if op == "ELIMINA":
            livello = "ALTO"
            richiede_doppia = True
            motivi.append("Rimozione definitiva di una soluzione dal catalogo pubblico.")
        else:
            livello = "MEDIO"
            motivi.append("Modifica al catalogo commerciale.")

    elif tp == "EMAIL":
        dest = str(p.get("destinatario") or "").strip().lower()
        allegato = p.get("allegato_nome") or p.get("allegato_percorso")
        esterna = "@" in dest and not dest.endswith(("@azienda.it", "@supervisorhq.local"))
        if allegato or esterna:
            livello = "ALTO"
            richiede_doppia = True
            if esterna:
                motivi.append(f"Invio verso destinatario esterno ({dest}).")
            if allegato:
                motivi.append(f"Invio con allegato ({allegato}).")
        else:
            livello = "MEDIO"
            motivi.append("Comunicazione email interna.")

    elif tp in {"RIUNIONE", "TICKET", "ACTION_ITEM"}:
        livello = "MEDIO"
        motivi.append("Operazione su agenda/operatività con impatto esterno o di team.")

    else:
        livello = "BASSO"
        motivi.append("Consultazione documentale in sola lettura.")

    return {
        "livello": livello,
        "motivi": motivi,
        "richiede_doppia_conferma": richiede_doppia,
    }