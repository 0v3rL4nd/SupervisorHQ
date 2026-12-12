"""Gmail HITL inbox router: draft triage, approval, regeneration, rejection, and deletion."""

from __future__ import annotations

import logging
from fastapi import APIRouter, Depends, HTTPException

from src.api.schemas import ApprovaEmailInboxRequest, RigeneraEmailInboxRequest
from src.core.auth import CurrentUser
from src.core.capabilities import require_admin, require_department
from src.services.inbox_service import (
    approve_inbox_email,
    delete_inbox_email,
    fetch_and_triage_inbox,
    regenerate_inbox_draft,
    reject_inbox_email,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Gmail Inbox HITL"])


@router.get("/inbox")
def get_posta_in_arrivo(
    user: CurrentUser = Depends(require_department("Segreteria", "Commerciale", "Assistenza Tecnica")),
):
    try:
        dati = fetch_and_triage_inbox(username=user.username, limit=10)
        return {"status": "ok", "dati": dati}
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[INBOX] Gmail read failed for user=%s", user.username)
        raise HTTPException(status_code=500, detail=f"Errore Gmail: {str(e)}")


@router.post("/inbox/{msg_id}/approva")
def api_approva_email_inbox(
    msg_id: str,
    req: ApprovaEmailInboxRequest,
    user: CurrentUser = Depends(
        require_department("Segreteria", "Commerciale", "Assistenza Tecnica", ruoli_ammessi={"manager"})
    ),
):
    try:
        result = approve_inbox_email(
            username=user.username,
            msg_id=msg_id,
            sender=req.mittente,
            subject=req.oggetto,
            body=req.testo_email,
            modified_reply=req.risposta_modificata,
        )
        return {"status": "ok", **result}
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[INBOX] Email approval execution failed for msg_id=%s", msg_id)
        raise HTTPException(status_code=500, detail=f"Errore esecuzione email: {str(e)}")


@router.post("/inbox/{msg_id}/rigenera")
def api_rigenera_email_inbox(
    msg_id: str,
    req: RigeneraEmailInboxRequest,
    user: CurrentUser = Depends(require_department("Segreteria", "Commerciale", "Assistenza Tecnica")),
):
    try:
        nuova_bozza = regenerate_inbox_draft(
            username=user.username,
            msg_id=msg_id,
            sender=req.mittente,
            subject=req.oggetto,
            body=req.testo_email,
            instructions=req.istruzioni_utente,
        )
        return {"status": "ok", "risposta_ai": nuova_bozza}
    except Exception as e:
        logger.exception("[INBOX] Draft regeneration failed for msg_id=%s", msg_id)
        raise HTTPException(status_code=500, detail=f"Errore rigenerazione bozza: {str(e)}")


@router.post("/inbox/{msg_id}/rifiuta")
def api_rifiuta_email_inbox(
    msg_id: str,
    user: CurrentUser = Depends(require_department("Segreteria", "Commerciale", "Assistenza Tecnica")),
):
    try:
        reject_inbox_email(username=user.username, msg_id=msg_id)
        return {"status": "ok", "messaggio": "Email rifiutata: nessuna azione eseguita."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore rifiuto email: {str(e)}")


@router.delete("/inbox/{msg_id}")
def api_elimina_email_inbox(
    msg_id: str,
    user: CurrentUser = Depends(require_admin()),
):
    try:
        delete_inbox_email(username=user.username, msg_id=msg_id)
        return {"status": "ok", "messaggio": "Email spostata nel cestino."}
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore eliminazione email: {str(e)}")
