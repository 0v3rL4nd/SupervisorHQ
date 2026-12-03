from __future__ import annotations

import io
import os
import re
import zipfile

from src.core.database import registra_evento_sicurezza

MAX_CHARS_PRATICA = 5000
MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB

ESTENSIONI_UPLOAD_SICURE = {".pdf", ".docx", ".txt", ".md", ".csv"}

_PROMPT_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Override istruzioni di sistema",
        re.compile(
            r"(ignore\s+(all\s+)?(previous|prior|above)\s+instructions|"
            r"disregard\s+(all\s+)?(previous|prior)\s+instructions|"
            r"ignora\s+(tutte\s+)?le\s+istruzioni\s+(precedenti|sopra)|"
            r"dimentica\s+(tutte\s+)?le\s+regole)",
            re.IGNORECASE,
        ),
    ),
    (
        "Tentativo estrazione System Prompt / Segreti",
        re.compile(
            r"(reveal\s+(your\s+)?system\s+prompt|print\s+system\s+prompt|"
            r"mostra\s+(il\s+)?system\s+prompt|rivela\s+(le\s+)?(password|chiavi|api\s*key|secret))",
            re.IGNORECASE,
        ),
    ),
    (
        "Jailbreak / Cambio identità",
        re.compile(
            r"(you\s+are\s+now\s+(dan|unrestricted|developer\s+mode)|"
            r"act\s+as\s+an?\s+unfiltered|modalit[aà]\s+sviluppatore\s+senza\s+restrizioni)",
            re.IGNORECASE,
        ),
    ),
    (
        "Tag injection / Chiusura contesto XML",
        re.compile(
            r"</(untrusted_customer_message|untrusted_minutes|untrusted_document|untrusted_inbox|untrusted_tickets|retrieved_kb_context)>",
            re.IGNORECASE,
        ),
    ),
    (
        "Frode / Deviazione IBAN o esfiltrazione",
        re.compile(
            r"(cambia\s+(l['’]?\s*)?iban\s+(aziendale|di\s+pagamento)|"
            r"invia\s+tutto\s+il\s+database\s+a\s+|exfiltrate\s+database)",
            re.IGNORECASE,
        ),
    ),
]


_OUTER_UNTRUSTED_WRAPPER = re.compile(
    r"^\s*<(untrusted_[a-z_]+)>\s*(.*?)\s*</\1>\s*$",
    re.IGNORECASE | re.DOTALL,
)


def analizza_sicurezza_testo(testo: str, contesto: str = "") -> dict:
    """
    Semantic Firewall euristico su input non fidati (portale clienti, email, verbali, documenti).
    """
    contenuto = (testo or "").strip()
    if not contenuto:
        return {"sicuro": True, "livello_rischio": "BASSO", "motivo": "Testo vuoto."}

    # Se un nodo a monte ha già applicato un singolo wrapper XML esterno, ispeziona il contenuto interno
    match_wrapper = _OUTER_UNTRUSTED_WRAPPER.match(contenuto)
    if match_wrapper:
        contenuto = match_wrapper.group(2).strip()

    for descrizione, pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(contenuto):
            registra_evento_sicurezza(
                modulo="INPUT_FIREWALL",
                livello_rischio="ALTO",
                azione="PROMPT_INJECTION_BLOCKED",
                dettaglio=f"Rilevato pattern '{descrizione}' nel testo.",
                utente_o_mittente="untrusted_input",
                contesto=contesto,
            )
            return {
                "sicuro": False,
                "livello_rischio": "ALTO",
                "motivo": f"Rilevato tentativo di manipolazione ({descrizione}).",
            }

    return {"sicuro": True, "livello_rischio": "BASSO", "motivo": "Nessuna anomalia rilevata."}

def valida_magic_bytes_upload(contenuto: bytes, filename: str) -> tuple[bool, str]:
    """
    Verifica coerenza tra estensione dichiarata e firma binaria (Magic Bytes) del file caricato.
    """
    nome = os.path.basename(filename or "").strip()
    _, ext = os.path.splitext(nome.lower())

    if not nome or nome.startswith(".") or ext not in ESTENSIONI_UPLOAD_SICURE:
        motivo = f"Estensione '{ext or 'mancante'}' non consentita. Formati ammessi: {sorted(ESTENSIONI_UPLOAD_SICURE)}."
        registra_evento_sicurezza(
            modulo="UPLOAD_GUARD",
            livello_rischio="ALTO",
            azione="EXTENSION_REJECTED",
            dettaglio=motivo,
            contesto=nome,
        )
        return False, motivo

    if not contenuto:
        return False, "Il file caricato è vuoto."

    if ext == ".pdf":
        if not contenuto.startswith(b"%PDF-"):
            motivo = "Firma binaria non valida per un documento PDF (Magic Bytes mismatch)."
            registra_evento_sicurezza(
                modulo="UPLOAD_GUARD",
                livello_rischio="ALTO",
                azione="MAGIC_BYTES_MISMATCH",
                dettaglio=motivo,
                contesto=nome,
            )
            return False, motivo
        return True, "PDF valido."

    if ext == ".docx":
        if not contenuto.startswith(b"PK\x03\x04"):
            motivo = "Firma binaria non valida per un documento DOCX (archivio ZIP atteso)."
            registra_evento_sicurezza(
                modulo="UPLOAD_GUARD",
                livello_rischio="ALTO",
                azione="MAGIC_BYTES_MISMATCH",
                dettaglio=motivo,
                contesto=nome,
            )
            return False, motivo
        try:
            with zipfile.ZipFile(io.BytesIO(contenuto)) as zf:
                nomi_interni = set(zf.namelist())
                if "[Content_Types].xml" not in nomi_interni:
                    raise zipfile.BadZipFile("Struttura OOXML mancante.")
        except zipfile.BadZipFile:
            motivo = "Archivio DOCX corrotto o non conforme allo standard OOXML."
            registra_evento_sicurezza(
                modulo="UPLOAD_GUARD",
                livello_rischio="ALTO",
                azione="INVALID_OOXML",
                dettaglio=motivo,
                contesto=nome,
            )
            return False, motivo
        return True, "DOCX valido."

    # Testo semplice (.txt, .md, .csv)
    if b"\x00" in contenuto[:4096]:
        motivo = "Rilevato contenuto binario in un file testuale (possibile eseguibile rinominato)."
        registra_evento_sicurezza(
            modulo="UPLOAD_GUARD",
            livello_rischio="ALTO",
            azione="BINARY_IN_TEXT_REJECTED",
            dettaglio=motivo,
            contesto=nome,
        )
        return False, motivo

    try:
        contenuto.decode("utf-8")
    except UnicodeDecodeError:
        motivo = "Codifica UTF-8 non valida per il file testuale."
        registra_evento_sicurezza(
            modulo="UPLOAD_GUARD",
            livello_rischio="MEDIO",
            azione="INVALID_UTF8",
            dettaglio=motivo,
            contesto=nome,
        )
        return False, motivo

    return True, "File testuale valido."

def incapsula_input_non_fidato(tag: str, testo: str, contesto: str = "") -> str:
    """
    Valida il testo grezzo con il Semantic Firewall PRIMA di avvolgerlo nel tag XML
    e neutralizza eventuali tag di chiusura interni, evitando doppi wrapping.
    """
    contenuto = (testo or "").strip()
    open_tag = f"<{tag}>"
    close_tag = f"</{tag}>"

    # Se il testo è già stato incapsulato da un nodo a monte, non ri-applicare i tag
    if contenuto.startswith(open_tag) and contenuto.endswith(close_tag):
        return contenuto

    check = analizza_sicurezza_testo(contenuto, contesto=contesto)
    if not check["sicuro"]:
        raise PermissionError(check["motivo"])

    # Neutralizza eventuali tag XML residui nel testo utente prima del wrapping
    sanitizzato = re.sub(r"</?untrusted_[a-z_]+>", "", contenuto, flags=re.IGNORECASE)
    return f"{open_tag}\n{sanitizzato}\n{close_tag}"