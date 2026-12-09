"""Facade retrocompatibile che riesporta rate limiter, input firewall e output DLP."""

import ollama

from src.core.security.input_firewall import (
    ESTENSIONI_UPLOAD_SICURE,
    MAX_CHARS_PRATICA,
    MAX_FILE_SIZE_BYTES,
    analizza_sicurezza_testo,
    incapsula_input_non_fidato,
    valida_magic_bytes_upload,
)
from src.core.security.output_dlp import (
    calcola_rischio_azione,
    ispeziona_output_dlp,
)
from src.core.security.rate_limiter import reset_rate_limit, verifica_rate_limit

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