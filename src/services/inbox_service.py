"""Gmail HITL inbox service: draft triage, approval, regeneration, rejection, and deletion."""

from __future__ import annotations

import logging
from typing import Any

from src.api.deps import CACHE_EMAIL_PER_UTENTE, get_office_graph
from src.core import security as sec_guard
from src.core.db import (
    elimina_email_elaborata,
    ottieni_email_elaborata,
    salva_email_elaborata,
)
from src.core.llm_router import genera_risposta_llm
from src.tools.email_tools import (
    elimina_email,
    invia_email,
    leggi_tutte_le_email,
    segna_email_come_letta,
)
from src.workflow.blackboard import registra_flusso_su_blackboard

logger = logging.getLogger(__name__)


def _triage_unread_email(username: str, email: dict[str, Any]) -> dict[str, Any]:
    """Run Semantic Firewall and read-only LLM draft triage on an unread incoming email."""
    msg_id = email["id"]
    elaborata = ottieni_email_elaborata(username, msg_id)
    if elaborata:
        return elaborata

    check_sec = sec_guard.analizza_sicurezza_testo(
        f"Oggetto: {email['oggetto']}\n\n{email['testo']}",
        contesto=f"email in arrivo ({email['mittente']})",
    )
    if not check_sec["sicuro"]:
        elaborata = {
            "stato_ai": "ERRORE",
            "reparto_ai": f"🛡️ BLOCCATO ({check_sec['livello_rischio']})",
            "risposta_ai": f"⚠️ Possibile Prompt Injection rilevato: {check_sec['motivo']}",
        }
    else:
        logger.info("[INBOX HITL - %s] Generating read-only draft for '%s'", username, email["oggetto"])
        try:
            prompt_bozza = (
                "Sei l'assistente di smistamento di SupervisorHQ. "
                "Analizza questa email in arrivo SENZA eseguire azioni. "
                "Indica in 1 riga il reparto competente (Agenda, Supporto, Fatturazione, Commerciale) "
                "e proponi una breve bozza di risposta o azione da far confermare all'operatore umano.\n\n"
                f"MITTENTE: {email['mittente']}\n"
                f"OGGETTO: {email['oggetto']}\n"
                f"TESTO:\n{email['testo']}"
            )
            risp = genera_risposta_llm(
                prompt=prompt_bozza,
                complexity="low",
                json_mode=False,
                caller="inbox_bozza_triage",
                username=username,
            )
            elaborata = {
                "stato_ai": "DA_CONFERMARE",
                "reparto_ai": "In attesa di conferma umana",
                "risposta_ai": risp.content,
            }
        except Exception as err:
            logger.exception("[INBOX HITL] Draft generation failed for msg_id=%s", msg_id)
            elaborata = {
                "stato_ai": "ERRORE",
                "reparto_ai": "Errore analisi bozza",
                "risposta_ai": f"Errore durante la generazione bozza: {err}",
            }

    salva_email_elaborata(
        username,
        msg_id,
        elaborata["stato_ai"],
        elaborata["reparto_ai"],
        elaborata["risposta_ai"],
    )
    return elaborata


def fetch_and_triage_inbox(username: str, limit: int = 10) -> list[dict[str, Any]]:
    """Fetch recent Gmail messages, enrich unread inbox emails with HITL AI drafts, and cache per user."""
    email_scaricate = leggi_tutte_le_email(username=username, limite=limit)
    risultati_arricchiti: list[dict[str, Any]] = []

    for email in email_scaricate:
        da_elaborare = email.get("in_arrivo", False) and email.get("non_letta", False)
        if not da_elaborare:
            esito_ai = {
                "stato_ai": "SOLO_VISIONE",
                "reparto_ai": "Inviata / Già letta" if not email.get("in_arrivo") else "Già letta",
                "risposta_ai": "Visualizzata solo in lettura (nessuna azione richiesta).",
            }
        else:
            esito_ai = _triage_unread_email(username, email)

        risultati_arricchiti.append({**email, **esito_ai})

    CACHE_EMAIL_PER_UTENTE[username] = risultati_arricchiti
    return risultati_arricchiti


def approve_inbox_email(
    username: str,
    msg_id: str,
    sender: str,
    subject: str,
    body: str,
    modified_reply: str | None = None,
) -> dict[str, Any]:
    """Approve an inbox draft either by sending a manual reply or invoking the LangGraph office workflow."""
    if modified_reply and modified_reply.strip():
        oggetto_re = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        esito_invio = invia_email(
            destinatario=sender,
            oggetto=oggetto_re,
            corpo=modified_reply.strip(),
            username=username,
        )
        segna_email_come_letta(msg_id, username=username)
        reparto = "Risposta manuale approvata"
        risposta = f"{modified_reply.strip()}\n\n[{esito_invio}]"
    else:
        pratica = {
            "email_in_ingresso": f"Oggetto: {subject}\n\n{body}",
            "mittente": sender,
            "storico_conversazione": [f"CLIENTE ({sender}): {body}"],
            "invia_email_finale": True,
            "traccia_blackboard": False,
        }
        config = {"configurable": {"thread_id": f"inbox_{username}_{msg_id}"}}
        esito = get_office_graph().invoke(pratica, config=config)
        segna_email_come_letta(msg_id, username=username)
        reparto = esito.get("motivo_assegnazione", "Autonomo")
        risposta = esito.get("risposta_coordinata", "Elaborazione completata.")

    salva_email_elaborata(username, msg_id, "ELABORATA", reparto, risposta)
    snap = registra_flusso_su_blackboard(
        canale="INBOX",
        richiedente=username,
        obiettivo=f"Email Gmail da {sender}: {subject}",
        passaggi=[
            {
                "agente": reparto,
                "obiettivo": f"Elaborazione email '{subject}'",
                "esito": risposta,
                "dati": {"msg_id": msg_id, "mittente": sender},
            }
        ],
    )
    return {
        "stato_ai": "ELABORATA",
        "reparto_ai": reparto,
        "risposta_ai": risposta,
        "task_id": snap["task_id"],
        "delegation_chain": snap["delegation_chain"],
    }


def regenerate_inbox_draft(
    username: str,
    msg_id: str,
    sender: str,
    subject: str,
    body: str,
    instructions: str,
) -> str:
    """Regenerate an email reply draft incorporating mandatory operator instructions."""
    prompt = (
        "Sei l'assistente di SupervisorHQ. Riscrivi una risposta email professionale, chiara e pronta "
        "all'invio basandoti sull'email originale del mittente e integrando OBBLIGATORIAMENTE "
        "le istruzioni o le modifiche scritte dall'operatore.\n"
        "Restituisci SOLO il testo finale del corpo dell'email, senza premesse né commenti.\n\n"
        f"MITTENTE ORIGINALE: {sender}\n"
        f"OGGETTO ORIGINALE: {subject}\n"
        f"TESTO EMAIL ORIGINALE:\n{body}\n\n"
        f"ISTRUZIONI / BOZZA DELL'OPERATORE:\n{instructions}"
    )
    risp = genera_risposta_llm(
        prompt=prompt,
        complexity="medium",
        json_mode=False,
        caller="inbox_rigenera_bozza",
        username=username,
    )
    nuova_bozza = risp.content
    salva_email_elaborata(
        username,
        msg_id,
        "DA_CONFERMARE",
        "Bozza rigenerata (in attesa di conferma)",
        nuova_bozza,
    )
    return nuova_bozza


def reject_inbox_email(username: str, msg_id: str) -> None:
    """Record manual rejection of an incoming email draft without running any tool."""
    salva_email_elaborata(
        username,
        msg_id,
        "RIFIUTATA",
        "Scartata dall'operatore",
        f"Azione bloccata manualmente da {username} (nessun tool eseguito).",
    )


def delete_inbox_email(username: str, msg_id: str) -> None:
    """Move a Gmail message to trash and remove its local triage record."""
    elimina_email(msg_id, username=username)
    elimina_email_elaborata(username, msg_id)
