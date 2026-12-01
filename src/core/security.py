import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from src.core.auth import normalizza_ruolo

RUOLI_DIPENDENTI_VALIDI = {"admin", "manager", "operatore"}

# Chiave segreta (in produzione va caricata da variabile d'ambiente / .env)
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "chiave_super_segreta_supervisorhq_2026")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

# Estrae automaticamente il token dall'header "Authorization: Bearer <token>"
security_scheme = HTTPBearer()


def crea_token(username: str, ruolo: str) -> str:
    """Genera un token JWT firmato contenente username (sub), ruolo e scadenza."""
    scadenza = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": username,
        "role": ruolo,
        "exp": scadenza
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def verifica_admin(credentials: HTTPAuthorizationCredentials = Depends(security_scheme)) -> str:
    """
    Verifica che il JWT sia valido e appartenga a un dipendente autorizzato
    (admin, manager o operatore). I controlli granulari per reparto/ruolo
    sono demandati agli endpoint e al PolicyEngine.
    """
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Sessione scaduta.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Token non valido.")

    username = payload.get("sub")
    ruolo_norm = normalizza_ruolo(payload.get("ruolo"))

    if not username or ruolo_norm not in RUOLI_DIPENDENTI_VALIDI:
        raise HTTPException(
            status_code=403,
            detail="Permessi insufficienti: accesso riservato ai dipendenti.",
        )

    return username