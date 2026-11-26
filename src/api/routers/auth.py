from __future__ import annotations

import traceback
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from src.api.deps import get_client_ip, get_current_user, get_current_user_with_exp
from src.core.auth import (
    CurrentUser,
    TokenResponse,
    authenticate_dipendente_with_lockout,
    revoke_token,
)
from src.core.database import (
    get_connection,
    ottieni_dipendente,
    registra_evento_sicurezza,
    verifica_password,
)
from src.core.google_auth import completa_autorizzazione, crea_url_autorizzazione
from src.core.security_guard import verifica_rate_limit

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login", response_model=TokenResponse)
def login_operatore(req: LoginRequest, request: Request):
    ip = get_client_ip(request)
    ok, retry = verifica_rate_limit(ip, "/api/v1/auth/login", max_richieste=5, finestra_sec=60)
    if not ok:
        registra_evento_sicurezza(
            modulo="AUTH",
            livello_rischio="MEDIO",
            azione="RATE_LIMIT_LOGIN",
            dettaglio=f"Rate limit superato su /api/v1/auth/login (retry={retry}s)",
            utente_o_mittente=req.username.strip() or "anonymous",
            contesto=f"ip={ip}",
        )
        raise HTTPException(
            status_code=429,
            detail=f"Troppi tentativi di accesso. Riprova tra {retry} secondi.",
            headers={"Retry-After": str(retry)},
        )

    try:
        with get_connection() as conn:
            token_resp = authenticate_dipendente_with_lockout(
                conn=conn,
                username=req.username,
                password=req.password,
                verify_password_fn=verifica_password,
            )
    except HTTPException as exc:
        registra_evento_sicurezza(
            modulo="AUTH",
            livello_rischio="ALTO" if exc.status_code == 423 else "MEDIO",
            azione="LOGIN_FAILED",
            dettaglio=str(exc.detail),
            utente_o_mittente=req.username.strip() or "anonymous",
            contesto=f"ip={ip};status={exc.status_code}",
        )
        raise

    registra_evento_sicurezza(
        modulo="AUTH",
        livello_rischio="BASSO",
        azione="LOGIN_SUCCESS",
        dettaglio=f"Login effettuato (jti={token_resp.jti})",
        utente_o_mittente=token_resp.username,
        contesto=f"ip={ip};ruolo={token_resp.ruolo};reparto={token_resp.reparto}",
    )
    return token_resp


@router.post("/logout")
def logout_operatore(
    request: Request,
    auth_data: tuple[CurrentUser, int] = Depends(get_current_user_with_exp),
):
    user, exp = auth_data
    ip = get_client_ip(request)
    with get_connection() as conn:
        revoke_token(conn, user, exp)
    registra_evento_sicurezza(
        modulo="AUTH",
        livello_rischio="BASSO",
        azione="LOGOUT_REVOKED",
        dettaglio=f"Sessione revocata (jti={user.jti})",
        utente_o_mittente=user.username,
        contesto=f"ip={ip}",
    )
    return {"status": "logged_out", "revoked_at": datetime.now(timezone.utc).isoformat()}


@router.get("/me")
def profilo_corrente(user: CurrentUser = Depends(get_current_user)):
    dip = ottieni_dipendente(user.username) or {}
    return {
        "username": user.username,
        "ruolo": user.ruolo,
        "reparto": user.reparto,
        "nome_completo": dip.get("nome_completo"),
        "email_aziendale": dip.get("email_aziendale"),
        "google_collegato": bool(dip.get("google_collegato")),
    }


@router.get("/google/status")
def stato_google_utente(user: CurrentUser = Depends(get_current_user)):
    dip = ottieni_dipendente(user.username)
    if not dip:
        raise HTTPException(status_code=404, detail="Dipendente non trovato.")
    return {
        "collegato": bool(dip.get("google_collegato")),
        "email_aziendale": dip.get("email_aziendale"),
    }


@router.get("/google/connect")
def avvia_collegamento_google(user: CurrentUser = Depends(get_current_user)):
    try:
        url = crea_url_autorizzazione(user.username)
        return {"auth_url": url}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore avvio OAuth Google: {str(e)}")


@router.get("/google/callback")
def callback_google(code: str, state: str):
    try:
        completa_autorizzazione(code=code, username=state)
        return RedirectResponse(url="/?google_connected=1")
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore callback Google: {str(e)}")