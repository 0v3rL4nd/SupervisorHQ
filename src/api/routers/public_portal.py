import os
import traceback
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import EmailStr

from src.api.deps import STATIC_DIR, ottieni_ip_client, ufficio
from src.api.schemas import RichiestaPratica, RispostaPratica
from src.core.database import lista_tutti_ticket, ottieni_tutte_le_soluzioni
from src.core.security_guard import (
    MAX_CHARS_PRATICA,
    analizza_sicurezza_testo,
    ispeziona_output_dlp,
    verifica_rate_limit,
)

router = APIRouter(tags=["Portale Clienti & Pagine"])


@router.get("/", response_class=HTMLResponse)
def serve_dashboard():
    index_path = os.path.join(STATIC_DIR, "index.html")
    with open(index_path, "r", encoding="utf-8") as f:
        return f.read()


from fastapi.responses import HTMLResponse, RedirectResponse


@router.get("/verbali")
def serve_verbali_workspace():
    """Reindirizza i vecchi link /verbali alla Single Page App unificata."""
    return RedirectResponse(url="/", status_code=302)


@router.get("/api/v1/soluzioni")
def get_soluzioni():
    try:
        return {"status": "ok", "dati": ottieni_tutte_le_soluzioni()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore DB soluzioni: {str(e)}")


@router.get("/api/v1/portale/ticket")
def get_ticket_cliente(email: EmailStr, request: Request):
    """Restituisce lo stato dei ticket associati a una specifica email cliente (sola lettura, rate-limited)."""
    ip = ottieni_ip_client(request)
    ok, retry = verifica_rate_limit(ip, "/api/v1/portale/ticket", max_richieste=10, finestra_sec=60)
    if not ok:
        raise HTTPException(
            status_code=429,
            detail=f"Troppe richieste. Riprova tra {retry} secondi.",
            headers={"Retry-After": str(retry)},
        )

    email_norm = str(email).strip().lower()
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
def smista_nuova_pratica(richiesta: RichiestaPratica, request: Request):
    ip = ottieni_ip_client(request)
    ok, retry = verifica_rate_limit(ip, "/api/v1/pratiche/nuova", max_richieste=5, finestra_sec=60)
    if not ok:
        raise HTTPException(
            status_code=429,
            detail=f"Troppe richieste inviate. Riprova tra {retry} secondi.",
            headers={"Retry-After": str(retry)},
        )

    if len(richiesta.testo_email) > MAX_CHARS_PRATICA:
        raise HTTPException(
            status_code=413,
            detail=f"Testo troppo lungo (massimo {MAX_CHARS_PRATICA} caratteri).",
        )

    check = analizza_sicurezza_testo(
        richiesta.testo_email,
        contesto=f"richiesta pubblica portale clienti ({richiesta.mittente})",
    )
    if not check["sicuro"]:
        print(f"🛡️ [PORTALE CLIENTI - BLOCCATO] {richiesta.mittente}: {check['motivo']}")
        raise HTTPException(
            status_code=403,
            detail=f"Richiesta bloccata per motivi di sicurezza ({check['livello_rischio']}): {check['motivo']}",
        )

    testo_isolato = (
        "<untrusted_customer_message>\n"
        f"{richiesta.testo_email}\n"
        "</untrusted_customer_message>"
    )

    pratica_iniziale = {
        "email_in_ingresso": testo_isolato,
        "mittente": richiesta.mittente,
        "storico_conversazione": [f"CLIENTE: {richiesta.testo_email}"],
        "invia_email_finale": True,
    }
    config = {"configurable": {"thread_id": richiesta.mittente}}

    try:
        risultato = ufficio.invoke(pratica_iniziale, config=config)

        risposta_grezza = risultato.get("risposta_coordinata", "Operazione completata con successo.")
        check_out = ispeziona_output_dlp(risposta_grezza, destinatario=richiesta.mittente)
        if not check_out["sicuro"]:
            print(f"🛡️ [PORTALE DLP - REDATTO] Violazioni verso {richiesta.mittente}: {check_out['violazioni']}")

        return RispostaPratica(
            status="COMPLETATA",
            reparto_lavorazione=risultato.get("motivo_assegnazione", "Autonomo"),
            risposta_inviata=check_out["testo_redatto"],
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore LangGraph: {str(e)}")