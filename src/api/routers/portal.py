import os
import traceback
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import EmailStr

from src.api.deps import STATIC_DIR, ottieni_ip_client, ufficio
from src.api.schemas import RichiestaPratica, RispostaPratica
from src.core.database import (
    aggiorna_profilo_crm,
    lista_tutti_ticket,
    ottieni_tutte_le_soluzioni,
)
from src.core.security_guard import (
    MAX_CHARS_PRATICA,
    analizza_sicurezza_testo,
    ispeziona_output_dlp,
    verifica_rate_limit,
)
from src.workflow.blackboard import registra_flusso_su_blackboard

router = APIRouter(tags=["Portale Clienti & Pagine"])


@router.get("/", response_class=HTMLResponse)
def serve_dashboard():
    index_path = os.path.join(STATIC_DIR, "index.html")
    with open(index_path, "r", encoding="utf-8") as f:
        return f.read()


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

    testo_pulito = richiesta.testo_email.strip()

    if len(testo_pulito) > MAX_CHARS_PRATICA:
        raise HTTPException(
            status_code=413,
            detail=f"Testo troppo lungo (massimo {MAX_CHARS_PRATICA} caratteri).",
        )

    check = analizza_sicurezza_testo(
        testo_pulito,
        contesto=f"richiesta pubblica portale clienti ({richiesta.mittente})",
    )
    if not check["sicuro"]:
        print(f"🛡️ [PORTALE CLIENTI - BLOCCATO] {richiesta.mittente}: {check['motivo']}")
        raise HTTPException(
            status_code=403,
            detail=f"Richiesta bloccata per motivi di sicurezza ({check['livello_rischio']}): {check['motivo']}",
        )

    pratica_iniziale = {
        "email_in_ingresso": testo_pulito,
        "mittente": richiesta.mittente,
        "storico_conversazione": [f"CLIENTE: {testo_pulito}"],
        "invia_email_finale": True,
    }
    config = {"configurable": {"thread_id": richiesta.mittente}}

    try:
        risultato = ufficio.invoke(pratica_iniziale, config=config)

        risposta_grezza = risultato.get("risposta_coordinata", "Operazione completata con successo.")
        check_out = ispeziona_output_dlp(risposta_grezza, destinatario=richiesta.mittente)
        if not check_out["sicuro"]:
            print(f"🛡️ [PORTALE DLP - REDATTO] Violazioni verso {richiesta.mittente}: {check_out['violazioni']}")

        reparto_lavorazione = risultato.get("motivo_assegnazione", "Autonomo")
        risposta_sicura = check_out["testo_redatto"]

        # Aggiorna scheda CRM e registra la catena di lavorazione sulla Blackboard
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
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore LangGraph: {str(e)}")