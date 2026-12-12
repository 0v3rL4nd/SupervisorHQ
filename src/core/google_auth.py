from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from src.core.config import (
    BASE_DIR,
    GOOGLE_CREDENTIALS_FILE as CREDENTIALS_FILE,
    GOOGLE_REDIRECT_URI as REDIRECT_URI,
    TOKENS_DIR,
    get_token_encryption_key,
)
from src.core.db import aggiorna_google_dipendente, ottieni_dipendente

# Allow Google to return previously granted superset scopes without error
os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]

_ENC_PREFIX = "enc:v1:"
OAUTH_STATE_TTL_SECONDS = 600

os.makedirs(TOKENS_DIR, exist_ok=True)

# Stores PKCE code_verifier between /connect and /callback, keyed by signed state token
_PKCE_VERIFIERS: dict[str, str] = {}


def _get_state_signing_key() -> bytes:
    """Derive a dedicated HMAC key for OAuth2 CSRF state signing."""
    return hashlib.sha256(f"oauth-state:{get_token_encryption_key()}".encode("utf-8")).digest()


def create_oauth_state(username: str) -> str:
    """Create an HMAC-SHA256 signed, expiring OAuth2 CSRF state token bound to `username`."""
    user_clean = (username or "").strip()
    if not user_clean:
        raise ValueError("Username obbligatorio per generare lo stato OAuth2.")
    raw_payload = f"{user_clean}|{int(time.time())}|{secrets.token_urlsafe(12)}".encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw_payload).decode("ascii")
    sig = hmac.new(_get_state_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_oauth_state(state: str, max_age_seconds: int = OAUTH_STATE_TTL_SECONDS) -> str:
    """Verify an HMAC-signed OAuth2 state token and return the authenticated username."""
    token = (state or "").strip()
    if "." not in token:
        raise ValueError("Stato OAuth2 non valido.")

    payload_b64, received_sig = token.rsplit(".", 1)
    expected_sig = hmac.new(
        _get_state_signing_key(),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(received_sig, expected_sig):
        raise ValueError("Firma dello stato OAuth2 non valida (possibile tentativo CSRF).")

    try:
        decoded = base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8")
        username, issued_at_str, _nonce = decoded.split("|", 2)
        issued_at = int(issued_at_str)
    except Exception as exc:
        raise ValueError("Payload dello stato OAuth2 corrotto.") from exc

    now = int(time.time())
    if now - issued_at > max_age_seconds or issued_at - now > 60:
        raise ValueError("Stato OAuth2 scaduto. Avvia nuovamente il collegamento Google.")
    if not username.strip():
        raise ValueError("Username mancante nello stato OAuth2.")
    return username.strip()


def _get_fernet() -> Fernet:
    """Return a Fernet cipher instance deriving a 32-byte key from the configured secret."""
    raw_key = get_token_encryption_key()
    try:
        return Fernet(raw_key.encode("utf-8"))
    except Exception:
        digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


def _scrivi_token_cifrato(token_path: str, json_payload: str) -> None:
    token_cifrato = _get_fernet().encrypt(json_payload.encode("utf-8")).decode("utf-8")
    with open(token_path, "w", encoding="utf-8") as f:
        f.write(f"{_ENC_PREFIX}{token_cifrato}")


def _leggi_token_cifrato(token_path: str) -> tuple[str, bool]:
    """Read and decrypt a stored OAuth token; return `(json_str, was_plaintext)`."""
    with open(token_path, "r", encoding="utf-8") as f:
        contenuto = f.read().strip()

    if contenuto.startswith(_ENC_PREFIX):
        cipher_txt = contenuto[len(_ENC_PREFIX):]
        try:
            plain = _get_fernet().decrypt(cipher_txt.encode("utf-8")).decode("utf-8")
            return plain, False
        except InvalidToken as exc:
            raise PermissionError(
                "Token Google corrotto o chiave di cifratura non valida. Ricollega l'account."
            ) from exc

    # Legacy plaintext token: return JSON and signal migration on next save
    return contenuto, True


def _percorso_token(username: str) -> str:
    safe_user = "".join(c for c in username if c.isalnum() or c in ("_", "-")).lower()
    return os.path.join(TOKENS_DIR, f"{safe_user}_token.json")


def crea_url_autorizzazione(username: str) -> str:
    """Generate a Google OAuth2 authorization URL with an HMAC-signed CSRF state and PKCE verifier."""
    signed_state = create_oauth_state(username)
    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
    )
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=signed_state,
    )
    if flow.code_verifier:
        _PKCE_VERIFIERS[signed_state] = flow.code_verifier
    return auth_url


def completa_autorizzazione(code: str, state: str) -> str:
    """Verify signed OAuth2 CSRF state, exchange the code, encrypt the token, and link the employee."""
    username = verify_oauth_state(state)
    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
    )
    verifier = _PKCE_VERIFIERS.pop(state, None)
    if verifier:
        flow.code_verifier = verifier

    flow.fetch_token(code=code)
    creds = flow.credentials

    token_path = _percorso_token(username)
    _scrivi_token_cifrato(token_path, creds.to_json())

    gmail_service = build("gmail", "v1", credentials=creds)
    profilo = gmail_service.users().getProfile(userId="me").execute()
    email_reale = profilo.get("emailAddress")

    aggiorna_google_dipendente(username, token_path, email_reale)
    return email_reale


def ottieni_credenziali_utente(username: str) -> Credentials:
    """Carica, decifra e aggiorna automaticamente le credenziali Google del singolo dipendente."""
    dip = ottieni_dipendente(username)
    if not dip or not dip.get("google_token_path"):
        raise PermissionError(
            f"L'utente '{username}' non ha ancora collegato il proprio account Google."
        )

    token_path = dip["google_token_path"]
    if not os.path.exists(token_path):
        raise PermissionError(
            f"Token Google mancante per '{username}'. Ripeti il collegamento dalla dashboard."
        )

    raw_json, era_in_chiaro = _leggi_token_cifrato(token_path)
    creds = Credentials.from_authorized_user_info(json.loads(raw_json), SCOPES)

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _scrivi_token_cifrato(token_path, creds.to_json())
    elif era_in_chiaro:
        # Migra automaticamente su disco i vecchi token non cifrati
        _scrivi_token_cifrato(token_path, creds.to_json())

    return creds