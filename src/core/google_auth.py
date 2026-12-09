from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from src.core.database import aggiorna_google_dipendente, ottieni_dipendente

# Evita errori se Google restituisce scope extra già concessi in precedenza
os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CREDENTIALS_FILE = os.path.join(BASE_DIR, "credentials.json")
TOKENS_DIR = os.path.join(BASE_DIR, "tokens")
REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "http://127.0.0.1:8000/api/v1/auth/google/callback")
_ENC_PREFIX = "enc:v1:"

os.makedirs(TOKENS_DIR, exist_ok=True)

# Conserva il code_verifier PKCE tra /connect e /callback
_PKCE_VERIFIERS: dict[str, str] = {}


def _get_fernet() -> Fernet:
    """Restituisce l'istanza Fernet derivando una chiave a 32 byte da env."""
    raw_key = (
        os.getenv("SUPERVISOR_TOKEN_KEY", "").strip()
        or os.getenv("JWT_SECRET_KEY", "").strip()
        or "chiave_super_segreta_supervisorhq_2026"
    )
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
    """Legge il token decifrandolo; restituisce (json_str, era_in_chiaro)."""
    with open(token_path, "r", encoding="utf-8") as f:
        contenuto = f.read().strip()

    if contenuto.startswith(_ENC_PREFIX):
        cipher_txt = contenuto[len(_ENC_PREFIX):]
        try:
            plain = _get_fernet().decrypt(cipher_txt.encode("utf-8")).decode("utf-8")
            return plain, False
        except InvalidToken as exc:
            raise PermissionError("Token Google corrotto o chiave di cifratura non valida. Ricollega l'account.") from exc

    # Token legacy in chiaro: restituisce il JSON e segnala migrazione necessaria
    return contenuto, True


def _percorso_token(username: str) -> str:
    safe_user = "".join(c for c in username if c.isalnum() or c in ("_", "-")).lower()
    return os.path.join(TOKENS_DIR, f"{safe_user}_token.json")


def crea_url_autorizzazione(username: str) -> str:
    """Genera l'URL OAuth2 di Google salvando il code_verifier PKCE per la callback."""
    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
    )
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=username,
    )
    if flow.code_verifier:
        _PKCE_VERIFIERS[username] = flow.code_verifier
    return auth_url


def completa_autorizzazione(code: str, username: str) -> str:
    """Scambia il codice OAuth2, cifra il token su disco e registra il collegamento del dipendente."""
    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=SCOPES,
        redirect_uri=REDIRECT_URI,
    )
    verifier = _PKCE_VERIFIERS.pop(username, None)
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
    import json
    creds = Credentials.from_authorized_user_info(json.loads(raw_json), SCOPES)

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _scrivi_token_cifrato(token_path, creds.to_json())
    elif era_in_chiaro:
        # Migra automaticamente su disco i vecchi token non cifrati
        _scrivi_token_cifrato(token_path, creds.to_json())

    return creds