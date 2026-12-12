from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.core.config import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    JWT_ALGORITHM as ALGORITHM,
    JWT_SECRET_KEY as SECRET_KEY,
    VALID_ROLES as RUOLI_DIPENDENTI_VALIDI,
    normalize_role,
)
from src.core.db.security_repo import is_sessione_revocata, registra_sessione_jwt

security_scheme = HTTPBearer(auto_error=False)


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


def estrai_payload_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Optional[dict]:
    """
    Decode JWT, validate signature/expiration, and verify that the jti
    has not been revoked via logout or SOC revocation.
    """
    if credentials is None:
        return None

    token = credentials.credentials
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