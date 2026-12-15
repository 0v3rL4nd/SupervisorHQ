"""Security package: password crypto, JWT auth, input firewall, upload guard, DLP, risk scoring, and rate limiting."""

from src.core.security.passwords import hash_password, verifica_password, verify_password
from src.core.security.input_firewall import (
    MAX_CHARS_PRATICA,
    analizza_sicurezza_testo,
    incapsula_input_non_fidato,
)
from src.core.security.jwt_auth import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    ALGORITHM,
    RUOLI_DIPENDENTI_VALIDI,
    SECRET_KEY,
    clear_auth_cookies,
    crea_refresh_token,
    crea_token,
    estrai_payload_token,
    get_current_username,
    ruota_refresh_token,
    security_scheme,
    set_auth_cookies,
)
from src.core.security.portal_otp import (
    crea_token_sessione_portale,
    genera_otp_portale,
    verifica_otp_portale,
    verifica_token_sessione_portale,
)
from src.core.security.fs_sandbox import find_docs_file, resolve_safe_docs_path
from src.core.security.output_dlp import ispeziona_output_dlp
from src.core.security.rate_limiter import reset_rate_limit, verifica_rate_limit
from src.core.security.risk_scoring import calcola_rischio_azione, calculate_action_risk
from src.core.security.upload_guard import (
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_UPLOAD_EXTENSIONS,
    ESTENSIONI_UPLOAD_SICURE,
    IMAGE_MIME_BY_EXT,
    MAX_FILE_SIZE_BYTES,
    valida_magic_bytes_upload,
    validate_chat_attachment_magic_bytes,
    validate_upload_magic_bytes,
)

__all__ = [
    "hash_password",
    "verify_password",
    "verifica_password",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "ALGORITHM",
    "RUOLI_DIPENDENTI_VALIDI",
    "SECRET_KEY",
    "crea_token",
    "crea_refresh_token",
    "ruota_refresh_token",
    "set_auth_cookies",
    "clear_auth_cookies",
    "estrai_payload_token",
    "get_current_username",
    "security_scheme",
    "genera_otp_portale",
    "verifica_otp_portale",
    "crea_token_sessione_portale",
    "verifica_token_sessione_portale",
    "MAX_CHARS_PRATICA",
    "analizza_sicurezza_testo",
    "incapsula_input_non_fidato",
    "resolve_safe_docs_path",
    "find_docs_file",
    "ispeziona_output_dlp",
    "reset_rate_limit",
    "verifica_rate_limit",
    "calculate_action_risk",
    "calcola_rischio_azione",
    "ALLOWED_IMAGE_EXTENSIONS",
    "ALLOWED_UPLOAD_EXTENSIONS",
    "ESTENSIONI_UPLOAD_SICURE",
    "IMAGE_MIME_BY_EXT",
    "MAX_FILE_SIZE_BYTES",
    "validate_chat_attachment_magic_bytes",
    "validate_upload_magic_bytes",
    "valida_magic_bytes_upload",
]