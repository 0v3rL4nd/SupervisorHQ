"""Public customer portal and SPA landing router."""

from __future__ import annotations

import logging
import os
from fastapi import APIRouter, Depends, HTTPException, Query, Form, Request, Response, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from pydantic import EmailStr
from starlette.concurrency import run_in_threadpool

from src.api.deps import (
    STATIC_DIR,
    enforce_semantic_firewall,
    get_office_graph,
    rate_limit,
)
from src.api.schemas import PortalOtpRequest, PortalOtpVerifyRequest, RichiestaPratica, RispostaPratica
from src.core.config import (
    COOKIE_SAMESITE,
    COOKIE_SECURE,
    PORTAL_SESSION_COOKIE_NAME,
    PORTAL_SESSION_TTL_SECONDS,
)
from src.core.db import (
    aggiorna_profilo_crm,
    lista_tutti_ticket,
    ottieni_tutte_le_soluzioni, ottieni_storico_chat_portale,
)
from src.core.security import (
    MAX_CHARS_PRATICA,
    genera_otp_portale,
    ispeziona_output_dlp,
    verifica_otp_portale,
    verifica_token_sessione_portale,
)
from src.services.multimodal_chat_service import (
    async_sse_from_sync_stream,
    esegui_chat_cliente_multimodale,
    stream_chat_cliente,
)
from src.workflow.blackboard import registra_flusso_su_blackboard

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Portale Clienti & Pagine"])


@router.get("/", response_class=HTMLResponse)
def serve_dashboard():
    index_path = os.path.join(STATIC_DIR, "index.html")
    with open(index_path, "r", encoding="utf-8") as f:
        return f.read()


@router.get("/verbali")
def serve_verbali_workspace():
    """Redirect legacy /verbali links to the unified Single Page App."""
    return RedirectResponse(url="/", status_code=302)


@router.get("/api/v1/soluzioni")
def get_soluzioni():
    try:
        return {"status": "ok", "dati": ottieni_tutte_le_soluzioni()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore DB soluzioni: {str(e)}")


def _get_verified_portal_email(request: Request) -> str | None:
    token = request.cookies.get(PORTAL_SESSION_COOKIE_NAME) or request.headers.get("X-Portal-Token")
    return verifica_token_sessione_portale(token)


def _require_verified_portal_email(request: Request, requested_email: str) -> str:
    verified = _get_verified_portal_email(request)
    target = str(requested_email).strip().lower()
    if not verified:
        raise HTTPException(
            status_code=401,
            detail="Verifica email richiesta: inserisci il codice OTP a 6 cifre inviato alla tua email.",
        )
    if verified != target:
        raise HTTPException(
            status_code=403,
            detail=f"Sessione verificata per '{verified}'. Verifica anche '{target}' via OTP per accedervi.",
        )
    return verified


@router.post("/api/v1/portale/auth/request-otp")
def api_request_portal_otp(
    req: PortalOtpRequest,
    ip: str = Depends(
        rate_limit(
            "/api/v1/portale/auth/request-otp",
            max_requests=5,
            window_sec=60,
            detail_template="Troppe richieste OTP. Riprova tra {retry} secondi.",
        )
    ),
):
    """Issue a 6-digit single-use OTP to verify customer email ownership."""
    try:
        info = genera_otp_portale(str(req.email), ip_address=ip)
        return {"status": "ok", **info}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/api/v1/portale/auth/verify-otp")
def api_verify_portal_otp(
    req: PortalOtpVerifyRequest,
    response: Response,
    ip: str = Depends(
        rate_limit(
            "/api/v1/portale/auth/verify-otp",
            max_requests=10,
            window_sec=60,
            detail_template="Troppi tentativi OTP. Riprova tra {retry} secondi.",
        )
    ),
):
    """Verify the 6-digit OTP and set an HMAC-signed HttpOnly customer portal session cookie."""
    try:
        portal_token = verifica_otp_portale(str(req.email), req.code, ip_address=ip)
        response.set_cookie(
            key=PORTAL_SESSION_COOKIE_NAME,
            value=portal_token,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite=COOKIE_SAMESITE,
            max_age=PORTAL_SESSION_TTL_SECONDS,
            path="/",
        )
        return {
            "status": "ok",
            "verified": True,
            "email": str(req.email).strip().lower(),
            "portal_token": portal_token,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/api/v1/portale/auth/session")
def api_get_portal_session(request: Request):
    """Check whether the customer currently holds a valid OTP-verified portal session."""
    email = _get_verified_portal_email(request)
    return {"status": "ok", "verified": bool(email), "email": email}


@router.post("/api/v1/portale/auth/logout")
def api_logout_portal_session(response: Response):
    """Clear the customer OTP session cookie."""
    response.delete_cookie(key=PORTAL_SESSION_COOKIE_NAME, path="/", samesite=COOKIE_SAMESITE)
    return {"status": "ok", "verified": False}


@router.get("/api/v1/portale/ticket")
def get_ticket_cliente(
    request: Request,
    email: EmailStr,
    _ip: str = Depends(rate_limit("/api/v1/portale/ticket", max_requests=10, window_sec=60)),
):
    """Return read-only support tickets associated with an OTP-verified customer email."""
    email_norm = _require_verified_portal_email(request, str(email))
    tutti = lista_tutti_ticket()
    miei = [
        {
            "codice_ticket": t.get("codice_ticket"),
            "problema": t.get("problema"),
            "priorita": t.get("priorita"),
            "stato": t.get("stato"),
            "data_creazione": t.get("data_creazione"),
        }
        for t in tutti
        if str(t.get("email_cliente", "")).strip().lower() == email_norm
    ]
    return {"status": "ok", "dati": miei}


@router.post("/api/v1/pratiche/nuova", response_model=RispostaPratica)
def smista_nuova_pratica(
    richiesta: RichiestaPratica,
    _ip: str = Depends(
        rate_limit(
            "/api/v1/pratiche/nuova",
            max_requests=5,
            window_sec=60,
            detail_template="Troppe richieste inviate. Riprova tra {retry} secondi.",
        )
    ),
):
    testo_pulito = richiesta.testo_email.strip()

    if len(testo_pulito) > MAX_CHARS_PRATICA:
        raise HTTPException(
            status_code=413,
            detail=f"Testo troppo lungo (massimo {MAX_CHARS_PRATICA} caratteri).",
        )

    enforce_semantic_firewall(
        testo_pulito,
        context=f"richiesta pubblica portale clienti ({richiesta.mittente})",
        error_prefix="Richiesta bloccata per motivi di sicurezza",
    )

    pratica_iniziale = {
        "email_in_ingresso": testo_pulito,
        "mittente": richiesta.mittente,
        "storico_conversazione": [f"CLIENTE: {testo_pulito}"],
        "invia_email_finale": True,
        "traccia_blackboard": False,
    }
    config = {"configurable": {"thread_id": richiesta.mittente}}

    try:
        risultato = get_office_graph().invoke(pratica_iniziale, config=config)

        risposta_grezza = risultato.get("risposta_coordinata", "Operazione completata con successo.")
        check_out = ispeziona_output_dlp(risposta_grezza, destinatario=richiesta.mittente)
        if not check_out["sicuro"]:
            logger.warning("[PORTAL DLP] Redacted output to %s: %s", richiesta.mittente, check_out["violazioni"])

        reparto_lavorazione = risultato.get("motivo_assegnazione", "Autonomo")
        risposta_sicura = check_out["testo_redatto"]

        aggiorna_profilo_crm(
            email_cliente=richiesta.mittente,
            nota_aggiuntiva=f"Richiesta Portale ({reparto_lavorazione}): {testo_pulito[:120]}",
        )
        registra_flusso_su_blackboard(
            canale="PORTALE",
            richiedente=richiesta.mittente,
            obiettivo=testo_pulito[:160],
            passaggi=[
                {
                    "agente": reparto_lavorazione,
                    "obiettivo": f"Smistamento pratica cliente ({reparto_lavorazione})",
                    "esito": risposta_sicura,
                    "dati": {"mittente": richiesta.mittente, "reparto": reparto_lavorazione},
                }
            ],
        )

        return RispostaPratica(
            status="COMPLETATA",
            reparto_lavorazione=reparto_lavorazione,
            risposta_inviata=risposta_sicura,
        )
    except PermissionError:
        raise
    except Exception as e:
        logger.exception("[PORTAL] LangGraph invocation failed for %s", richiesta.mittente)
        raise HTTPException(status_code=500, detail=f"Errore LangGraph: {str(e)}")


@router.get("/api/v1/portale/chat/storico")
def api_storico_chat_portale(
    request: Request,
    email: EmailStr,
    session_id: str = Query("default"),
    _ip: str = Depends(rate_limit("/api/v1/portale/chat/storico", max_requests=20, window_sec=60)),
):
    """Restituisce la cronologia della chat self-service del cliente (protetta da verifica OTP)."""
    email_norm = _require_verified_portal_email(request, str(email))
    dati = ottieni_storico_chat_portale(email_cliente=email_norm, session_id=session_id, limite=40)
    return {"status": "ok", "dati": dati}


@router.post("/api/v1/portale/chat")
async def api_chat_cliente_multimodale(
    request: Request,
    email: EmailStr = Form(...),
    domanda: str = Form(""),
    session_id: str = Form("default"),
    modalita: str = Form("auto"),
    file: UploadFile | None = File(None),
    _ip: str = Depends(
        rate_limit(
            "/api/v1/portale/chat",
            max_requests=10,
            window_sec=60,
            detail_template="Troppe richieste inviate. Riprova tra {retry} secondi.",
        )
    ),
):
    """Chat multi-modale & colloquiale per clienti con lettura documenti/immagini e proposta pratiche HITL."""
    try:
        contenuto = await file.read() if file else None
        filename = file.filename if file else None
        email_norm = str(email).strip().lower()
        verified_email = _get_verified_portal_email(request)
        esito = await run_in_threadpool(
            esegui_chat_cliente_multimodale,
            email_cliente=email_norm,
            domanda=domanda,
            session_id=session_id,
            modalita=modalita,
            file_bytes=contenuto,
            filename=filename,
            email_verificata=(verified_email == email_norm),
        )
        return esito
    except HTTPException:
        raise
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[PORTAL CHAT] Errore per %s", email)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/v1/portale/chat/stream")
async def api_chat_cliente_stream(
    request: Request,
    email: EmailStr = Form(...),
    domanda: str = Form(""),
    session_id: str = Form("default"),
    modalita: str = Form("auto"),
    file: UploadFile | None = File(None),
    _ip: str = Depends(
        rate_limit(
            "/api/v1/portale/chat/stream",
            max_requests=15,
            window_sec=60,
            detail_template="Troppe richieste inviate. Riprova tra {retry} secondi.",
        )
    ),
):
    """SSE streaming endpoint for Public Customer Portal Chat (colloquial + multimodal + HITL)."""
    contenuto = await file.read() if file else None
    filename = file.filename if file else None
    email_norm = str(email).strip().lower()
    verified_email = _get_verified_portal_email(request)

    return StreamingResponse(
        async_sse_from_sync_stream(
            lambda: stream_chat_cliente(
                email_cliente=email_norm,
                domanda=domanda,
                session_id=session_id,
                modalita=modalita,
                file_bytes=contenuto,
                filename=filename,
                email_verificata=(verified_email == email_norm),
            )
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
