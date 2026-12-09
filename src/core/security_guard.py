"""Facade retrocompatibile che riesporta rate limiter, input firewall e output DLP."""

import sys
import ollama

from src.core.security.input_firewall import (
    ESTENSIONI_UPLOAD_SICURE,
    MAX_CHARS_PRATICA,
    MAX_FILE_SIZE_BYTES,
    analizza_sicurezza_testo as _analizza_sicurezza_testo_impl,
    incapsula_input_non_fidato,
    valida_magic_bytes_upload as _valida_magic_bytes_upload_impl,
)
from src.core.security.output_dlp import (
    calcola_rischio_azione,
    ispeziona_output_dlp as _ispeziona_output_dlp_impl,
)
from src.core.security.rate_limiter import (
    reset_rate_limit,
    verifica_rate_limit as _verifica_rate_limit_impl,
)


def analizza_sicurezza_testo(testo: str, contesto: str = "") -> dict:
    """Facade dinamica che propaga eventuali monkeypatch su `src.core.security_guard`."""
    sg_mod = sys.modules.get(__name__)
    patched = getattr(sg_mod, "analizza_sicurezza_testo", None) if sg_mod is not None else None
    if callable(patched) and patched is not analizza_sicurezza_testo:
        return patched(testo, contesto)
    return _analizza_sicurezza_testo_impl(testo, contesto)


def ispeziona_output_dlp(testo: str, destinatario: str = "") -> dict:
    """Facade dinamica che propaga eventuali monkeypatch su `src.core.security_guard`."""
    sg_mod = sys.modules.get(__name__)
    patched = getattr(sg_mod, "ispeziona_output_dlp", None) if sg_mod is not None else None
    if callable(patched) and patched is not ispeziona_output_dlp:
        return patched(testo, destinatario)
    return _ispeziona_output_dlp_impl(testo, destinatario)


def verifica_rate_limit(
    ip: str,
    endpoint: str,
    max_richieste: int = 5,
    finestra_sec: int = 60,
) -> tuple[bool, int]:
    """Facade dinamica che propaga eventuali monkeypatch su `src.core.security_guard`."""
    sg_mod = sys.modules.get(__name__)
    patched = getattr(sg_mod, "verifica_rate_limit", None) if sg_mod is not None else None
    if callable(patched) and patched is not verifica_rate_limit:
        return patched(ip, endpoint, max_richieste=max_richieste, finestra_sec=finestra_sec)
    return _verifica_rate_limit_impl(ip, endpoint, max_richieste=max_richieste, finestra_sec=finestra_sec)


def valida_magic_bytes_upload(contenuto: bytes, filename: str) -> tuple[bool, str]:
    """Facade dinamica che propaga eventuali monkeypatch su `src.core.security_guard`."""
    sg_mod = sys.modules.get(__name__)
    patched = getattr(sg_mod, "valida_magic_bytes_upload", None) if sg_mod is not None else None
    if callable(patched) and patched is not valida_magic_bytes_upload:
        return patched(contenuto, filename)
    return _valida_magic_bytes_upload_impl(contenuto, filename)


__all__ = [
    "ollama",
    "MAX_CHARS_PRATICA",
    "MAX_FILE_SIZE_BYTES",
    "ESTENSIONI_UPLOAD_SICURE",
    "verifica_rate_limit",
    "reset_rate_limit",
    "analizza_sicurezza_testo",
    "valida_magic_bytes_upload",
    "ispeziona_output_dlp",
    "calcola_rischio_azione",
    "incapsula_input_non_fidato",
]