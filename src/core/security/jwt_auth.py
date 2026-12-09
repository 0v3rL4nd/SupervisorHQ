from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.core.auth import normalizza_ruolo
from src.core.database import is_sessione_revocata, registra_sessione_jwt

RUOLI_DIPENDENTI_VALIDI = {"admin", "manager", "operatore"}

SECRET_KEY = os.getenv("JWT_SECRET_KEY", "chiave_super_segreta_supervisorhq_2026")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

security_scheme = HTTPBearer(auto_error=False)


def crea_token(username: str, ruolo: str, ip_address: str = "unknown") -> str:
    """Genera un token JWT firmato con jti univoco e registra la sessione attiva su SQLite."""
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
    Decodifica il JWT, verifica firma/scadenza e controlla che il `jti`
    non sia stato revocato dal SOC o tramite logout.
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
    ruolo_norm = normalizza_ruolo(ruolo_raw)

    if not username or ruolo_norm not in RUOLI_DIPENDENTI_VALIDI:
        raise HTTPException(
            status_code=403,
            detail="Permessi insufficienti: accesso riservato ai dipendenti.",
        )

    return payload


def verifica_admin(payload: Optional[dict] = Depends(estrai_payload_token)) -> str:
    """Restituisce lo username del dipendente autenticato dopo aver verificato JWT e stato revoca."""
    if not payload:
        raise HTTPException(status_code=401, detail="Autenticazione richiesta.")
    return str(payload["sub"])