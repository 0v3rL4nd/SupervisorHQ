import traceback
from fastapi import APIRouter, Depends, HTTPException

from src.agents.ticket_resolution_agent import (
    genera_bozza_risoluzione_ticket,
    rigenera_bozza_risoluzione_ticket,
)
from src.api.schemas import (
    AggiornaStatoTicketRequest,
    AggiornaTicketRequest,
    CommittaRisoluzioneTicketRequest,
    CreaTicketAdminRequest,
    RigeneraTicketRequest,
)
from src.core.auth import CurrentUser
from src.core.capabilities import require_admin, require_department
from src.core.database import lista_tutti_ticket
from src.tools.email_tools import invia_email
from src.tools.ticket_tools import (
    aggiorna_stato_ticket,
    aggiorna_ticket,
    apri_ticket,
    elimina_ticket,
)

router = APIRouter(prefix="/api/v1/amministrazione/ticket", tags=["Ticket Assistenza Tecnica"])


@router.get("")
def get_ticket_admin(
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    try:
        return {"status": "ok", "dati": lista_tutti_ticket()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore DB ticket: {str(e)}")


@router.put("/{codice_ticket}/stato")
def put_stato_ticket(
    codice_ticket: str,
    req: AggiornaStatoTicketRequest,
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    try:
        aggiornato = aggiorna_stato_ticket(codice_ticket, req.stato)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore aggiornamento ticket: {str(e)}")

    if not aggiornato:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")

    return {"status": "ok", "messaggio": f"Ticket {codice_ticket} aggiornato a {req.stato.upper()}."}


@router.post("")
def api_crea_ticket_admin(
    req: CreaTicketAdminRequest,
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    try:
        nuovo = apri_ticket(req.email_cliente, req.problema, req.priorita)
        return {"status": "ok", "dati": nuovo}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore creazione ticket: {str(e)}")


@router.put("/{codice_ticket}")
def api_aggiorna_ticket(
    codice_ticket: str,
    req: AggiornaTicketRequest,
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    try:
        aggiornato = aggiorna_ticket(codice_ticket, req.problema, req.priorita, req.stato)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not aggiornato:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")
    return {"status": "ok", "messaggio": f"Ticket {codice_ticket} aggiornato."}


@router.delete("/{codice_ticket}")
def api_elimina_ticket(
    codice_ticket: str,
    user: CurrentUser = Depends(require_admin()),
):
    eliminato = elimina_ticket(codice_ticket)
    if not eliminato:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")
    return {"status": "ok", "messaggio": f"Ticket {codice_ticket} eliminato."}


@router.post("/{codice_ticket}/proponi-risoluzione")
def api_proponi_risoluzione_ticket(
    codice_ticket: str,
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    ticket = next((t for t in lista_tutti_ticket() if t["codice_ticket"] == codice_ticket), None)
    if not ticket:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")
    try:
        bozza = genera_bozza_risoluzione_ticket(ticket)
        return {"status": "ok", "dati": bozza}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore analisi ticket: {str(e)}")


@router.post("/{codice_ticket}/rigenera-risoluzione")
def api_rigenera_risoluzione_ticket(
    codice_ticket: str,
    req: RigeneraTicketRequest,
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    ticket = next((t for t in lista_tutti_ticket() if t["codice_ticket"] == codice_ticket), None)
    if not ticket:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")
    if not req.istruzioni_utente.strip():
        raise HTTPException(status_code=400, detail="Inserisci almeno un'istruzione per rigenerare.")
    try:
        bozza = rigenera_bozza_risoluzione_ticket(ticket, req.bozza_corrente, req.istruzioni_utente.strip())
        return {"status": "ok", "dati": bozza}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore rigenerazione risoluzione: {str(e)}")


@router.post("/{codice_ticket}/committa-risoluzione")
def api_committa_risoluzione_ticket(
    codice_ticket: str,
    req: CommittaRisoluzioneTicketRequest,
    user: CurrentUser = Depends(require_department("Assistenza Tecnica", ruoli_ammessi={"manager"})),
):
    ticket = next((t for t in lista_tutti_ticket() if t["codice_ticket"] == codice_ticket), None)
    if not ticket:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")
    try:
        esito_email = "Nessuna email inviata."
        if req.invia_email_cliente and req.risposta_cliente.strip():
            esito_email = invia_email(
                destinatario=ticket["email_cliente"],
                oggetto=req.oggetto_email.strip() or f"[{codice_ticket}] Aggiornamento assistenza",
                corpo=req.risposta_cliente.strip(),
                username=user.username,
            )
        aggiorna_stato_ticket(codice_ticket, req.nuovo_stato.upper())
        return {
            "status": "ok",
            "messaggio": f"Ticket {codice_ticket} aggiornato a {req.nuovo_stato.upper()}. {esito_email}",
        }
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore commit risoluzione ticket: {str(e)}")