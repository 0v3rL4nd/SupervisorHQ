"""Meeting minutes HITL router: text/file upload, action regeneration, approval, calendar check, and deletion."""

from __future__ import annotations

import logging
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool

from src.agents.minutes import (
    elabora_verbale,
    esegui_azione_verbale,
    rigenera_azione_verbale,
    verifica_slot_azione_verbale,
)
from src.api.schemas import (
    AggiornaAzioneVerbaleRequest,
    ApprovaAzioneVerbaleRequest,
    RigeneraAzioneVerbaleRequest,
    VerbaleTestoRequest,
)
from src.core.job_queue import accoda_job, registra_job_handler
from src.core.auth import CurrentUser
from src.core.capabilities import get_current_employee, require_admin
from src.core.db import (
    aggiorna_azione_verbale,
    aggiorna_stato_azione_verbale,
    elimina_verbale,
    lista_verbali,
    ottieni_azione_verbale,
    registra_evento_sicurezza,
)
from src.core.security import MAX_FILE_SIZE_BYTES, analizza_sicurezza_testo, calcola_rischio_azione
from src.tools.document_parser import estrai_testo_da_bytes
from src.workflow.blackboard import registra_flusso_su_blackboard

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Meeting Minutes HITL"])

_MAPPA_TIPO_AZIONE_AGENTE = {
    "RIUNIONE": "AGENTE_SEGRETERIA",
    "EMAIL": "AGENTE_COMMERCIALE",
    "TICKET": "AGENTE_SUPPORTO",
    "FATTURA": "AGENTE_CONTABILITA",
}


def _traccia_verbale_su_blackboard(risultato: dict, username: str, fonte: str) -> dict:
    azioni = risultato.get("azioni") or []
    passaggi = [
        {
            "agente": "AGENTE_OPERATIVO",
            "obiettivo": f"Analisi verbale ({fonte}): {risultato.get('titolo', 'Riunione')}",
            "esito": risultato.get("riepilogo") or f"Estratte {len(azioni)} azioni da confermare.",
            "dati": {"fonte": fonte, "azioni_estratte": len(azioni)},
        }
    ]
    for az in azioni:
        tipo = str(az.get("tipo") or "").upper()
        ag_target = az.get("agente_competente") or _MAPPA_TIPO_AZIONE_AGENTE.get(tipo, "AGENTE_OPERATIVO")
        passaggi.append({
            "agente": ag_target,
            "obiettivo": f"Azione {tipo} (in attesa HITL)",
            "esito": az.get("descrizione", ""),
            "dati": {"tipo": tipo, "stato": az.get("stato", "DA_CONFERMARE")},
        })

    return registra_flusso_su_blackboard(
        canale="VERBALI",
        richiedente=username,
        obiettivo=f"Verbale ({fonte}): {risultato.get('titolo', 'Riunione')}",
        passaggi=passaggi,
    )


def _job_handler_verbale_file(payload: dict) -> dict:
    risultato = elabora_verbale(
        payload["testo"],
        username=payload["username"],
        fonte=payload["fonte"],
    )
    _traccia_verbale_su_blackboard(risultato, payload["username"], payload["fonte"])
    return risultato


registra_job_handler("VERBALE_UPLOAD", _job_handler_verbale_file)


@router.get("/verbali")
def api_lista_verbali(user: CurrentUser = Depends(get_current_employee)):
    try:
        verbali = lista_verbali(username=user.username, is_admin=user.is_admin)
        for v in verbali:
            for az in v.get("azioni", []):
                az["rischio"] = calcola_rischio_azione(az.get("tipo", ""), az.get("payload"))
        return {"status": "ok", "dati": verbali}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore lettura verbali: {str(e)}")


@router.post("/verbali/azioni/{azione_id}/rigenera")
def api_rigenera_azione_verbale(
    azione_id: int,
    req: RigeneraAzioneVerbaleRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    if not req.istruzioni_utente.strip():
        raise HTTPException(status_code=400, detail="Inserisci almeno una nota o istruzione per rigenerare.")
    try:
        res = rigenera_azione_verbale(
            azione_id=azione_id,
            istruzioni_utente=req.istruzioni_utente.strip(),
            payload_corrente=req.payload,
            username=user.username,
            is_admin=user.is_admin,
        )
        return {"status": "ok", "dati": res}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[MINUTES] Action regeneration failed for azione_id=%s", azione_id)
        raise HTTPException(status_code=500, detail=f"Errore rigenerazione azione: {str(e)}")


@router.post("/verbali/azioni/{azione_id}/approva")
def api_approva_azione_verbale(
    azione_id: int,
    req: ApprovaAzioneVerbaleRequest | None = None,
    user: CurrentUser = Depends(get_current_employee),
):
    try:
        azione = ottieni_azione_verbale(azione_id)
        if not azione:
            raise ValueError(f"Azione #{azione_id} non trovata.")

        rischio = calcola_rischio_azione(azione["tipo"], azione.get("payload"))
        dual_approved = False
        if rischio["richiede_doppia_conferma"]:
            motivo = (req.motivo_conferma or "").strip() if req else ""
            if not (req and req.conferma_critica and len(motivo) >= 5):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Azione ad ALTO RISCHIO ({' '.join(rischio['motivi'])}). "
                        "Richiesta doppia conferma con un motivo esplicito (min. 5 caratteri)."
                    ),
                )
            dual_approved = True
            registra_evento_sicurezza(
                modulo="HITL",
                livello_rischio="ALTO",
                azione="APPROVATA_CON_CONFERMA",
                dettaglio=f"Azione #{azione_id} ({azione['tipo']}) approvata. Motivo: {motivo}",
                utente_o_mittente=user.username,
                contesto="doppia_conferma_hitl",
            )

        res = esegui_azione_verbale(
            azione_id,
            username=user.username,
            is_admin=user.is_admin,
            dual_approved=dual_approved,
        )
        ag_exec = _MAPPA_TIPO_AZIONE_AGENTE.get(str(azione.get("tipo") or "").upper(), "AGENTE_OPERATIVO")
        registra_flusso_su_blackboard(
            canale="VERBALI",
            richiedente=user.username,
            obiettivo=f"Commit HITL azione #{azione_id} ({azione['tipo']})",
            passaggi=[
                {
                    "agente": ag_exec,
                    "obiettivo": azione.get("descrizione", ""),
                    "esito": str(res.get("esito") or "Eseguita con successo"),
                    "dati": {"azione_id": azione_id, "tipo": azione["tipo"]},
                }
            ],
        )
        return {"status": "ok", "dati": res}
    except HTTPException:
        raise
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[MINUTES] Action execution failed for azione_id=%s", azione_id)
        raise HTTPException(status_code=500, detail=f"Errore esecuzione azione: {str(e)}")


@router.post("/verbali/testo")
def api_verbale_da_testo(
    req: VerbaleTestoRequest,
    async_mode: bool = Query(False),
    user: CurrentUser = Depends(get_current_employee),
):
    testo = (req.testo or "").strip()
    if not testo:
        raise HTTPException(status_code=400, detail="Il testo del verbale è vuoto.")
    try:
        if async_mode:
            chk = analizza_sicurezza_testo(testo, contesto=f"elabora_verbale ({user.username})")
            if not chk.get("sicuro", False):
                raise HTTPException(
                    status_code=403,
                    detail=f"Verbale bloccato dal Semantic Firewall ({chk.get('livello_rischio', 'ALTO')}): {chk.get('motivo', 'contenuto non sicuro')}",
                )
            job = accoda_job(
                "VERBALE_UPLOAD",
                {"testo": testo, "username": user.username, "fonte": "TESTO"},
                created_by=user.username,
                max_retries=1,
            )
            return {"status": "queued", "job": job}

        risultato = elabora_verbale(testo, username=user.username, fonte="TESTO")
        _traccia_verbale_su_blackboard(risultato, user.username, "TESTO")
        return {"status": "ok", "dati": risultato}
    except HTTPException:
        raise
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.exception("[MINUTES] Text analysis failed")
        raise HTTPException(status_code=500, detail=f"Errore analisi verbale: {str(e)}")


@router.post("/verbali/upload")
async def api_verbale_da_file(
    file: UploadFile = File(...),
    async_mode: bool = Query(False),
    user: CurrentUser = Depends(get_current_employee),
):
    try:
        contenuto = await file.read()
        if len(contenuto) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File troppo grande. Limite massimo consentito: {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB.",
            )
        testo = await run_in_threadpool(estrai_testo_da_bytes, contenuto, file.filename or "verbale.txt")
        if not testo:
            raise HTTPException(status_code=400, detail="Impossibile estrarre testo dal file caricato.")
        fonte = f"FILE:{file.filename}"

        if async_mode:
            chk = await run_in_threadpool(analizza_sicurezza_testo, testo, f"elabora_verbale ({user.username})")
            if not chk.get("sicuro", False):
                raise HTTPException(
                    status_code=403,
                    detail=f"Verbale bloccato dal Semantic Firewall ({chk.get('livello_rischio', 'ALTO')}): {chk.get('motivo', 'contenuto non sicuro')}",
                )
            job = accoda_job(
                "VERBALE_UPLOAD",
                {"testo": testo, "username": user.username, "fonte": fonte},
                created_by=user.username,
                max_retries=1,
            )
            return {"status": "queued", "job": job}

        risultato = await run_in_threadpool(elabora_verbale, testo, user.username, fonte)
        await run_in_threadpool(_traccia_verbale_su_blackboard, risultato, user.username, fonte)
        return {"status": "ok", "dati": risultato}
    except HTTPException:
        raise
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[MINUTES] File analysis failed")
        raise HTTPException(status_code=500, detail=f"Errore elaborazione file: {str(e)}")


@router.post("/verbali/azioni/{azione_id}/rifiuta")
def api_rifiuta_azione_verbale(
    azione_id: int,
    user: CurrentUser = Depends(get_current_employee),
):
    ok = aggiorna_stato_azione_verbale(azione_id, "RIFIUTATA", f"Rifiutata da {user.username}")
    if not ok:
        raise HTTPException(status_code=404, detail="Azione non trovata.")
    return {"status": "ok", "messaggio": "Azione rifiutata."}


@router.put("/verbali/azioni/{azione_id}")
def api_aggiorna_azione_verbale(
    azione_id: int,
    req: AggiornaAzioneVerbaleRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    ok = aggiorna_azione_verbale(azione_id, req.descrizione, req.payload)
    if not ok:
        raise HTTPException(status_code=404, detail="Azione non trovata.")
    return {"status": "ok", "messaggio": "Azione aggiornata e riportata in attesa di conferma."}


@router.get("/verbali/azioni/{azione_id}/verifica-calendar")
def api_verifica_calendar_azione(
    azione_id: int,
    user: CurrentUser = Depends(get_current_employee),
):
    try:
        res = verifica_slot_azione_verbale(azione_id, username=user.username, is_admin=user.is_admin)
        return {"status": "ok", "dati": res}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[MINUTES] Calendar verification failed for azione_id=%s", azione_id)
        raise HTTPException(status_code=500, detail=f"Errore verifica calendario: {str(e)}")


@router.delete("/verbali/{verbale_id}")
def api_elimina_verbale(
    verbale_id: int,
    user: CurrentUser = Depends(require_admin()),
):
    ok = elimina_verbale(verbale_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Verbale non trovato.")
    return {"status": "ok", "messaggio": f"Verbale #{verbale_id} eliminato."}
