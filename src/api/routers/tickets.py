import re
import traceback
from fastapi import APIRouter, Depends, HTTPException

from src.agents.compliance_agent import esegui_analisi_compliance
from src.agents.security_agent import esegui_analisi_sicurezza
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
from src.core.config import INTERNAL_EMAIL_DOMAINS
from src.core.db import (
    get_ticket_by_code,
    lista_dipendenti,
    lista_tutti_ticket,
    ottieni_contesto_crm_cliente,
)
from src.tools.email_tools import invia_email
from src.tools.ticket_tools import (
    aggiorna_stato_ticket,
    aggiorna_ticket,
    apri_ticket,
    elimina_ticket,
)
from src.workflow.blackboard import registra_flusso_su_blackboard

router = APIRouter(prefix="/api/v1/amministrazione/ticket", tags=["Ticket Assistenza Tecnica"])
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _employee_emails_set() -> set[str]:
    try:
        return {
            str(d.get("email_aziendale") or "").strip().lower()
            for d in lista_dipendenti()
            if d.get("email_aziendale")
        }
    except Exception:
        return set()


def _is_internal_corporate_domain(email: str) -> bool:
    em = (email or "").strip().lower()
    if not em or "@" not in em:
        return True
    return any(em.endswith(dom) for dom in INTERNAL_EMAIL_DOMAINS)


def _is_internal_operator_email(email: str) -> bool:
    """Return True if `email` belongs to an internal employee or internal company domain."""
    em = (email or "").strip().lower()
    if _is_internal_corporate_domain(em):
        return True
    return em in _employee_emails_set()


def _estrai_email_cliente_esterna(testo: str, exclude_emails: set[str] | None = None) -> str | None:
    """Extract the first non-internal, non-operator email mentioned inside a ticket description."""
    excluded = (exclude_emails or set()) | _employee_emails_set()
    for match in _EMAIL_RE.findall(testo or ""):
        cand = match.strip().lower()
        if not _is_internal_corporate_domain(cand) and cand not in excluded:
            return cand
    return None


def _risolvi_email_cliente_ticket(ticket: dict, *, persist: bool = True) -> tuple[str, bool]:
    """
    Ensure a ticket points to the real customer email.
    If `ticket['email_cliente']` is missing or belongs to an internal operator while
    `ticket['problema']` explicitly names an external customer email, resolve and heal it automatically.
    Returns `(resolved_email, was_auto_resolved)`.
    """
    current = str(ticket.get("email_cliente") or "").strip().lower()
    if not _is_internal_operator_email(current):
        return current, False

    extracted = _estrai_email_cliente_esterna(str(ticket.get("problema") or ""), exclude_emails={current})
    if extracted:
        codice = str(ticket.get("codice_ticket") or "").strip()
        if persist and codice:
            try:
                aggiorna_ticket(codice, email_cliente=extracted)
            except Exception:
                pass
        ticket["email_cliente"] = extracted
        return extracted, True

    return current, False


@router.get("")
def get_ticket_admin(
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    try:
        tickets = lista_tutti_ticket()
        for t in tickets:
            _risolvi_email_cliente_ticket(t, persist=True)
        return {"status": "ok", "dati": tickets}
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
        aggiornato = aggiorna_ticket(
            codice_ticket,
            req.problema,
            req.priorita,
            req.stato,
            email_cliente=str(req.email_cliente) if req.email_cliente else None,
        )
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
    ticket = get_ticket_by_code(codice_ticket)
    if not ticket:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")
    try:
        resolved_email, auto_fixed = _risolvi_email_cliente_ticket(ticket, persist=True)
        contesto_crm = ottieni_contesto_crm_cliente(resolved_email)
        bozza = genera_bozza_risoluzione_ticket(ticket)

        passaggi = [
            {
                "agente": "AGENTE_SUPPORTO",
                "obiettivo": f"Analisi tecnica ticket {codice_ticket} ({resolved_email})",
                "esito": bozza.get("diagnosi_tecnica") or bozza.get("risposta_cliente") or "Bozza tecnica generata.",
                "dati": {
                    "codice_ticket": codice_ticket,
                    "priorita": ticket.get("priorita"),
                    "tier_crm": (contesto_crm.get("profilo") or {}).get("tier_cliente", "STANDARD"),
                },
            }
        ]
        iterazioni_peer = 0
        testo_prob = (ticket.get("problema") or "").lower()

        # Consulto peer-to-peer automatico se il ticket tocca sicurezza o compliance/fatturazione
        if any(k in testo_prob for k in ("sicurezz", "attacc", "token", "access", "blocc", "breach")):
            parere_sec = esegui_analisi_sicurezza(
                f"Valuta impatti di sicurezza per ticket {codice_ticket}: {ticket.get('problema')}",
                {"contributi": {"AGENTE_SUPPORTO": [{"esito": passaggi[0]["esito"]}]}},
                user=user,
            )
            passaggi.append({
                "agente": "AGENTE_SICUREZZA",
                "obiettivo": f"Consulto peer sicurezza su {codice_ticket}",
                "esito": parere_sec.get("risposta", ""),
                "dati": parere_sec.get("dati", {}),
            })
            iterazioni_peer += 1

        if any(k in testo_prob for k in ("gdpr", "privacy", "fattur", "rimbors", "contratto", "dati")):
            parere_comp = esegui_analisi_compliance(
                f"Verifica vincoli GDPR/contrattuali per ticket {codice_ticket}: {ticket.get('problema')}",
                {"contributi": {"AGENTE_SUPPORTO": [{"esito": passaggi[0]["esito"]}]}},
                user=user,
            )
            passaggi.append({
                "agente": "AGENTE_COMPLIANCE",
                "obiettivo": f"Consulto peer compliance su {codice_ticket}",
                "esito": parere_comp.get("risposta", ""),
                "dati": parere_comp.get("dati", {}),
            })
            iterazioni_peer += 1

        snap = registra_flusso_su_blackboard(
            canale="TICKET",
            richiedente=user.username,
            obiettivo=f"[{codice_ticket}] Risoluzione AI: {(ticket.get('problema') or '')[:120]}",
            passaggi=passaggi,
            iterazioni_peer=iterazioni_peer,
        )
        if isinstance(bozza, dict):
            bozza["blackboard_task_id"] = snap["task_id"]
            bozza["delegation_chain"] = snap["delegation_chain"]
            bozza["email_destinatario_risolta"] = resolved_email
            bozza["email_auto_corretta"] = auto_fixed

        return {
            "status": "ok",
            "dati": bozza,
            "task_id": snap["task_id"],
            "delegation_chain": snap["delegation_chain"],
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore analisi ticket: {str(e)}")


@router.post("/{codice_ticket}/rigenera-risoluzione")
def api_rigenera_risoluzione_ticket(
    codice_ticket: str,
    req: RigeneraTicketRequest,
    user: CurrentUser = Depends(require_department("Assistenza Tecnica")),
):
    ticket = get_ticket_by_code(codice_ticket)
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
    ticket = get_ticket_by_code(codice_ticket)
    if not ticket:
        raise HTTPException(status_code=404, detail=f"Ticket {codice_ticket} non trovato.")
    try:
        destinatario = (
            str(req.email_destinatario).strip().lower()
            if req.email_destinatario
            else str(ticket.get("email_cliente") or "").strip().lower()
        )
        auto_corrected_note = ""
        if _is_internal_operator_email(destinatario):
            # Automatically resolve the real external customer email from the ticket text if present
            extracted = _estrai_email_cliente_esterna(
                str(ticket.get("problema") or ""),
                exclude_emails={destinatario},
            )
            if extracted:
                destinatario = extracted
                aggiorna_ticket(codice_ticket, email_cliente=destinatario)
                auto_corrected_note = f" (destinatario cliente rilevato automaticamente: {destinatario})"

        esito_email = "Nessuna email inviata."
        if req.invia_email_cliente and req.risposta_cliente.strip():
            # Strictly block internal corporate/placeholder addresses; if an operator reused their own external
            # personal email (e.g. Gmail) on a self-test ticket with no other client mentioned, allow explicit override.
            if _is_internal_corporate_domain(destinatario) or (
                _is_internal_operator_email(destinatario) and not req.email_destinatario
            ):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Invio bloccato: '{destinatario or '(mancante)'}' risulta un indirizzo interno/operatore "
                        "e non del cliente. Correggi il destinatario prima di inviare la risposta."
                    ),
                )
            if destinatario != str(ticket.get("email_cliente") or "").strip().lower():
                aggiorna_ticket(codice_ticket, email_cliente=destinatario)
            esito_email = invia_email(
                destinatario=destinatario,
                oggetto=req.oggetto_email.strip() or f"[{codice_ticket}] Aggiornamento assistenza",
                corpo=req.risposta_cliente.strip(),
                username=user.username,
            )
        aggiorna_stato_ticket(codice_ticket, req.nuovo_stato.upper())

        passaggi_commit = [
            {
                "agente": "AGENTE_SUPPORTO",
                "obiettivo": f"Chiusura/aggiornamento ticket {codice_ticket} -> {req.nuovo_stato.upper()}",
                "esito": f"Stato ticket aggiornato a {req.nuovo_stato.upper()} da {user.username}.",
                "dati": {"codice_ticket": codice_ticket, "nuovo_stato": req.nuovo_stato.upper()},
            }
        ]
        if req.invia_email_cliente and req.risposta_cliente.strip():
            passaggi_commit.append({
                "agente": "AGENTE_SEGRETERIA",
                "obiettivo": f"Invio risposta risolutiva a {destinatario}",
                "esito": esito_email,
                "dati": {"destinatario": destinatario},
            })

        snap = registra_flusso_su_blackboard(
            canale="TICKET",
            richiedente=user.username,
            obiettivo=f"[{codice_ticket}] Commit risoluzione HITL ({req.nuovo_stato.upper()})",
            passaggi=passaggi_commit,
        )

        return {
            "status": "ok",
            "messaggio": f"Ticket {codice_ticket} aggiornato a {req.nuovo_stato.upper()}.{auto_corrected_note} {esito_email}",
            "destinatario_usato": destinatario,
            "task_id": snap["task_id"],
            "delegation_chain": snap["delegation_chain"],
        }
    except HTTPException:
        raise
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore commit risoluzione ticket: {str(e)}")