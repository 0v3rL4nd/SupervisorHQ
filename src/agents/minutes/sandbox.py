"""Filesystem sandboxing helpers for reading and saving meeting minutes documents within docs/."""

from __future__ import annotations

import os
import re
from datetime import datetime

from src.agents.minutes.schemas import ESTENSIONI_CONSENTITE
from src.core.config import BASE_DIR, DOCS_DIR, TZ_ROME
from src.core.security import find_docs_file, resolve_safe_docs_path
from src.tools.document_parser import estrai_testo_da_bytes


def percorso_assoluto_progetto(percorso_rel: str) -> str:
    return os.path.join(BASE_DIR, percorso_rel)


def salva_verbale_txt(titolo: str, testo: str) -> str:
    """Salva il testo del verbale incollato come file .txt dentro docs/ e restituisce il nome file."""
    os.makedirs(DOCS_DIR, exist_ok=True)

    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", (titolo or "verbale").strip()).strip("_").lower()[:40] or "verbale"
    ts = datetime.now(TZ_ROME).strftime("%Y%m%d_%H%M%S")
    nome_file = f"verbale_{ts}_{slug}.txt"

    with open(os.path.join(DOCS_DIR, nome_file), "w", encoding="utf-8") as f:
        f.write(testo)
    return nome_file


def percorso_sicuro_in_docs(percorso_rel: str) -> str | None:
    """Verifica che il percorso risolto sia strettamente dentro docs/ e con estensione consentita."""
    return resolve_safe_docs_path(
        percorso_rel,
        docs_dir=DOCS_DIR,
        base_dir=BASE_DIR,
        base_relative=True,
        allowed_extensions=ESTENSIONI_CONSENTITE,
        block_dotfiles=True,
    )


def cerca_documento_locale(nome_doc: str) -> str | None:
    """Cerca il documento ESCLUSIVAMENTE nella cartella docs/ con whitelist estensioni."""
    return find_docs_file(
        nome_doc,
        docs_dir=DOCS_DIR,
        base_dir=BASE_DIR,
        allowed_extensions=ESTENSIONI_CONSENTITE,
        block_dotfiles=True,
        recursive=True,
        return_relative_to_base=True,
    )


def leggi_documento_locale(percorso_rel: str, max_chars: int = 12000) -> str:
    """Estrae il testo solo da file validati dentro docs/."""
    abs_path = percorso_sicuro_in_docs(percorso_rel)
    if not abs_path:
        raise PermissionError(
            f"Accesso negato al file '{percorso_rel}': fuori dalla sandbox docs/ o estensione non consentita."
        )
    with open(abs_path, "rb") as f:
        contenuto = f.read()
    testo = estrai_testo_da_bytes(contenuto, os.path.basename(abs_path))
    return (testo or "")[:max_chars]