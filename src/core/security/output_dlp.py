from __future__ import annotations

import re
from typing import Any

from src.core.config import DEV_FALLBACK_SECRET
from src.core.db.security_repo import registra_evento_sicurezza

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
        re.compile(
            rf"\b(sk-[A-Za-z0-9]{{20,}}|AIza[0-9A-Za-z_-]{{35}}|{re.escape(DEV_FALLBACK_SECRET)})\b"
        ),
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
    Inspect and redact sensitive data or technical secrets before returning output
    to employees or the public client portal.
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