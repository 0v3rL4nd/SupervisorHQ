"""JWT access tokens, HttpOnly cookie transport, and rotating refresh tokens with reuse detection."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.core.config import (
    ACCESS_COOKIE_NAME,
    ACCESS_TOKEN_EXPIRE_MINUTES,
    COOKIE_SAMESITE,
    COOKIE_SECURE,
    JWT_ALGORITHM as ALGORITHM,
    JWT_SECRET_KEY as SECRET_KEY,
    REFRESH_COOKIE_NAME,
    REFRESH_TOKEN_EXPIRE_DAYS,
    VALID_ROLES as RUOLI_DIPENDENTI_VALIDI,
    normalize_role,
)
from src.core.db.security_repo import (
    is_sessione_revocata,
    ottieni_refresh_token,
    registra_evento_sicurezza,
    registra_sessione_jwt,
    revoca_famiglia_refresh_tokens,
    revoca_tutte_sessioni_utente,
    ruota_refresh_token_db,
    salva_refresh_token,
)

security_scheme = HTTPBearer(auto_error=False)


def _hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def crea_token(username: str, ruolo: str, ip_address: str = "unknown") -> str:
    """Generate a signed JWT with unique jti and register the active session in SQLite."""
    scadenza = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    jti = uuid.uuid4().hex
    payload = {
        "jti": jti,
        "sub": username,
        "ruolo": ruolo,
        "role": ruolo,
        "exp": scadenza,
    }
    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
    registra_sessione_jwt(
        jti=jti,
        username=username,
        ip_address=ip_address,
        expires_at_iso=scadenza.isoformat(),
    )
    return token


def crea_refresh_token(
    username: str,
    ip_address: str = "unknown",
    family_id: Optional[str] = None,
) -> str:
    """Create a cryptographically random opaque refresh token and store its SHA-256 hash in SQLite."""
    raw = secrets.token_urlsafe(48)
    fam = family_id or uuid.uuid4().hex
    expires_at = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    salva_refresh_token(
        token_hash=_hash_refresh_token(raw),
        family_id=fam,
        username=username,
        ip_address=ip_address,
        expires_at_iso=expires_at.isoformat(),
    )
    return raw


def ruota_refresh_token(raw_token: str, ip_address: str = "unknown") -> tuple[str, str]:
    """
    Validate and rotate a refresh token.
    - If a previously revoked/rotated token is replayed, revokes the ENTIRE token family and all
      active JWT sessions for that user (reuse detection) and raises HTTP 401.
    Returns `(username, new_raw_refresh_token)`.
    """
    cleaned = (raw_token or "").strip()
    if not cleaned:
        raise HTTPException(status_code=401, detail="Refresh token mancante.")

    old_hash = _hash_refresh_token(cleaned)
    record = ottieni_refresh_token(old_hash)
    if not record:
        raise HTTPException(status_code=401, detail="Refresh token non valido.")

    username = str(record["username"])
    family_id = str(record["family_id"])

    if int(record.get("revoked") or 0) != 0:
        # Potential token theft / replay attack -> revoke entire family & active sessions
        revoca_famiglia_refresh_tokens(family_id)
        revoca_tutte_sessioni_utente(username, revoked_by="refresh_reuse_detection")
        registra_evento_sicurezza(
            modulo="AUTH_REFRESH",
            livello_rischio="CRITICO",
            azione="REFRESH_TOKEN_REUSE_DETECTED",
            dettaglio=f"Rilevato riutilizzo di refresh token revocato per '{username}' (family={family_id[:10]}). Sessioni revocate.",
            utente_o_mittente=username,
            contesto=f"ip={ip_address}",
        )
        raise HTTPException(
            status_code=401,
            detail="Sessione compromessa o già ruotata: tutte le sessioni sono state revocate. Effettua nuovamente il login.",
        )

    try:
        exp_dt = datetime.fromisoformat(str(record["expires_at"]))
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        if exp_dt <= datetime.now(timezone.utc):
            revoca_famiglia_refresh_tokens(family_id)
            raise HTTPException(status_code=401, detail="Refresh token scaduto. Effettua nuovamente il login.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Refresh token corrotto.")

    new_raw = secrets.token_urlsafe(48)
    new_hash = _hash_refresh_token(new_raw)
    new_exp = datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    ruota_refresh_token_db(
        old_token_hash=old_hash,
        new_token_hash=new_hash,
        family_id=family_id,
        username=username,
        ip_address=ip_address,
        new_expires_at_iso=new_exp.isoformat(),
    )
    return username, new_raw


def set_auth_cookies(response: Response, access_token: str, refresh_token: Optional[str] = None) -> None:
    """Attach HttpOnly, SameSite=Lax access and refresh cookies to an HTTP response."""
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    if refresh_token:
        response.set_cookie(
            key=REFRESH_COOKIE_NAME,
            value=refresh_token,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite=COOKIE_SAMESITE,
            max_age=REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            path="/api/v1/auth",
        )


def clear_auth_cookies(response: Response) -> None:
    """Clear HttpOnly access and refresh cookies on logout."""
    response.delete_cookie(key=ACCESS_COOKIE_NAME, path="/", samesite=COOKIE_SAMESITE)
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/api/v1/auth", samesite=COOKIE_SAMESITE)


def estrai_payload_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Optional[dict]:
    """
    Extract JWT from `Authorization: Bearer` header or `shq_access_token` HttpOnly cookie,
    validate signature/expiration, and verify jti revocation status in SQLite.
    """
    token: Optional[str] = None
    if credentials is not None and credentials.credentials:
        token = credentials.credentials
    else:
        cookie_tok = request.cookies.get(ACCESS_COOKIE_NAME)
        if cookie_tok:
            token = cookie_tok

    if not token:
        return None

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Sessione scaduta.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Token non valido.")

    jti = payload.get("jti")
    if is_sessione_revocata(jti):
        raise HTTPException(status_code=401, detail="Sessione revocata. Effettua nuovamente il login.")

    username = payload.get("sub")
    ruolo_raw = payload.get("ruolo") or payload.get("role")
    ruolo_norm = normalize_role(ruolo_raw)

    if not username or ruolo_norm not in RUOLI_DIPENDENTI_VALIDI:
        raise HTTPException(
            status_code=403,
            detail="Permessi insufficienti: accesso riservato ai dipendenti.",
        )

    return payload


def get_current_username(payload: Optional[dict] = Depends(estrai_payload_token)) -> str:
    """Return the authenticated employee username after verifying JWT and revocation status."""
    if not payload:
        raise HTTPException(status_code=401, detail="Autenticazione richiesta.")
    return str(payload["sub"])
