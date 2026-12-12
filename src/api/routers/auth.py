"""Authentication, session management, capabilities, and Google OAuth2 router."""

from __future__ import annotations

import logging
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse

from src.api.deps import rate_limit
from src.api.schemas import LoginRequest
from src.core.auth import CurrentUser, normalizza_ruolo
from src.core.capabilities import calcola_capabilities, get_current_employee
from src.core.db import (
    autentica_dipendente,
    ottieni_dipendente,
    registra_evento_sicurezza,
    registra_tentativo_login_fallito,
    reset_lockout_account,
    revoca_sessione_jwt,
    verifica_stato_lockout,
)
from src.core.google_auth import completa_autorizzazione, crea_url_autorizzazione
from src.core.security import crea_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["Autenticazione & Google OAuth"])


@router.post("/login")
def login_operatore(
    req: LoginRequest,
    ip: str = Depends(
        rate_limit(
            "/api/v1/auth/login",
            max_requests=10,
            window_sec=60,
            detail_template="Troppi tentativi di accesso da questo IP. Riprova tra {retry} secondi.",
        )
    ),
):
    username_clean = req.username.strip()
    bloccato, sec_residui = verifica_stato_lockout(username_clean)
    if bloccato:
        registra_evento_sicurezza(
            modulo="AUTH_LOCKOUT",
            livello_rischio="ALTO",
            azione="LOGIN_BLOCKED_423",
            dettaglio=f"Tentativo su account bloccato '{username_clean}' (residui {sec_residui}s).",
            utente_o_mittente=username_clean or "unknown",
            contesto=f"ip={ip}",
        )
        raise HTTPException(
            status_code=423,
            detail=f"Account temporaneamente bloccato per sicurezza. Riprova tra {sec_residui} secondi o contatta il SOC.",
            headers={"Retry-After": str(sec_residui)},
        )

    dipendente = autentica_dipendente(username_clean, req.password)
    if not dipendente:
        tentativi, appena_bloccato, _sec_blocco = registra_tentativo_login_fallito(
            username=username_clean,
            ip_address=ip,
            max_tentativi=5,
            durata_minuti=15,
        )
        if appena_bloccato:
            registra_evento_sicurezza(
                modulo="AUTH_LOCKOUT",
                livello_rischio="ALTO",
                azione="ACCOUNT_LOCKED",
                dettaglio=f"Account '{username_clean}' bloccato dopo {tentativi} tentativi falliti.",
                utente_o_mittente=username_clean or "unknown",
                contesto=f"ip={ip}",
            )
        else:
            registra_evento_sicurezza(
                modulo="AUTH",
                livello_rischio="MEDIO",
                azione="LOGIN_FAILED",
                dettaglio=f"Credenziali errate per '{username_clean}' (tentativo {tentativi}/5).",
                utente_o_mittente=username_clean or "unknown",
                contesto=f"ip={ip}",
            )
        raise HTTPException(status_code=401, detail="Credenziali non valide.")

    reset_lockout_account(dipendente["username"])
    ruolo_norm = normalizza_ruolo(dipendente["ruolo"])
    token = crea_token(dipendente["username"], ruolo_norm, ip_address=ip)
    return {
        "access_token": token,
        "token_type": "bearer",
        "username": dipendente["username"],
        "nome": dipendente["nome_completo"],
        "ruolo": ruolo_norm,
        "reparto": dipendente["reparto"],
    }


@router.get("/me")
def get_profilo_corrente(user: CurrentUser = Depends(get_current_employee)):
    """Return the authenticated profile after verifying the JWT session has not been revoked."""
    return {
        "username": user.username,
        "ruolo": user.ruolo,
        "reparto": user.reparto,
        "is_admin": user.is_admin,
        "assegnazioni": [a.model_dump() for a in user.tutte_le_assegnazioni()],
    }


@router.get("/capabilities")
def get_capabilities_utente(user: CurrentUser = Depends(get_current_employee)):
    """Return enabled frontend modules, widgets, and tools across all assignments of the user."""
    return {"status": "ok", "dati": calcola_capabilities(user)}


@router.post("/logout")
def logout_operatore(user: CurrentUser = Depends(get_current_employee)):
    """Immediately revoke the current JWT session in SQLite."""
    if user.jti:
        revoca_sessione_jwt(user.jti, revoked_by=f"logout:{user.username}")
    return {"status": "ok", "messaggio": f"Logout effettuato e sessione revocata per {user.username}."}


@router.get("/google/status")
def stato_google_utente(user: CurrentUser = Depends(get_current_employee)):
    dip = ottieni_dipendente(user.username)
    if not dip:
        raise HTTPException(status_code=404, detail="Dipendente non trovato.")
    return {
        "collegato": bool(dip.get("google_collegato")),
        "email_aziendale": dip.get("email_aziendale"),
    }


@router.get("/google/connect")
def avvia_collegamento_google(user: CurrentUser = Depends(get_current_employee)):
    try:
        url = crea_url_autorizzazione(user.username)
        return {"auth_url": url}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore avvio OAuth Google: {str(e)}")


@router.get("/google/callback")
def callback_google(code: str, state: str):
    """Handle Google OAuth2 callback after validating the HMAC-signed CSRF state token."""
    try:
        completa_autorizzazione(code=code, state=state)
        return RedirectResponse(url="/?google_connected=1")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[AUTH] Google OAuth2 callback failed")
        raise HTTPException(status_code=500, detail=f"Errore callback Google: {str(e)}")