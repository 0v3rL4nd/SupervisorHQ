import os
import traceback
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from src.agents.minutes_agent import (
    elabora_verbale,
    esegui_azione_verbale,
    rigenera_azione_verbale,
    verifica_slot_azione_verbale,
)
from src.api.deps import DOCS_DIR
from src.api.schemas import (
    AggiornaAzioneVerbaleRequest,
    ApprovaAzioneVerbaleRequest,
    RigeneraAzioneVerbaleRequest,
    VerbaleTestoRequest,
)
from src.core.async_jobs import registra_job_handler, accoda_job
from src.core.auth import CurrentUser
from src.core.capabilities import get_current_employee, require_admin, require_department
from src.core.database import (
    aggiorna_azione_verbale,
    aggiorna_stato_azione_verbale,
    elimina_verbale,
    imposta_acl_documento,
    lista_verbali,
    ottieni_acl_documento,
    ottieni_azione_verbale,
    registra_evento_sicurezza,
    utente_puo_leggere_documento,
)
from src.core.rbac_rag import indicizza_documento_rbac
from src.core.security_guard import (
    MAX_FILE_SIZE_BYTES,
    analizza_sicurezza_testo,
    calcola_rischio_azione,
    valida_magic_bytes_upload,
)
from src.tools.document_parser import estrai_testo_da_bytes
from src.workflow.blackboard import registra_flusso_su_blackboard

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Verbali HITL & Archivio Documenti"])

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


def _job_handler_kb_reindex(payload: dict) -> dict:
    esito = _sincronizza_indice_kb()
    registra_evento_sicurezza(
        modulo="KB_INDEX",
        livello_rischio="BASSO",
        azione="KB_REINDEXED",
        dettaglio=esito,
        utente_o_mittente=payload.get("username", "sistema"),
        contesto="background_job",
    )
    return {"messaggio": esito}


registra_job_handler("VERBALE_UPLOAD", _job_handler_verbale_file)
registra_job_handler("KB_REINDEX", _job_handler_kb_reindex)


# --- VERBALI DI RIUNIONE ---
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
        traceback.print_exc()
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
            registra_evento_sicurezza(
                modulo="HITL",
                livello_rischio="ALTO",
                azione="APPROVATA_CON_CONFERMA",
                dettaglio=f"Azione #{azione_id} ({azione['tipo']}) approvata. Motivo: {motivo}",
                utente_o_mittente=user.username,
                contesto="doppia_conferma_hitl",
            )

        res = esegui_azione_verbale(azione_id, username=user.username, is_admin=user.is_admin)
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
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Errore esecuzione azione: {str(e)}")


@router.post("/verbali/testo")
def api_verbale_da_testo(
    req: VerbaleTestoRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    if not req.testo.strip():
        raise HTTPException(status_code=400, detail="Il testo del verbale è vuoto.")
    try:
        risultato = elabora_verbale(req.testo.strip(), username=user.username, fonte="TESTO")
        _traccia_verbale_su_blackboard(risultato, user.username, "TESTO")
        return {"status": "ok", "dati": risultato}
    except Exception as e:
        traceback.print_exc()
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
            job = accoda_job(
                "VERBALE_UPLOAD",
                {"testo": testo, "username": user.username, "fonte": fonte},
                created_by=user.username,
            )
            return {"status": "queued", "job": job}

        risultato = await run_in_threadpool(elabora_verbale, testo, user.username, fonte)
        await run_in_threadpool(_traccia_verbale_su_blackboard, risultato, user.username, fonte)
        return {"status": "ok", "dati": risultato}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        traceback.print_exc()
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
        res = verifica_slot_azione_verbale(azione_id, username=user.username)
        return {"status": "ok", "dati": res}
    except (ValueError, PermissionError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        traceback.print_exc()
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


# --- ARCHIVIO DOCUMENTI AZIENDALI (cartella docs/ & Knowledge Base RBAC) ---
@router.get("/documenti")
def api_lista_documenti(user: CurrentUser = Depends(get_current_employee)):
    """Restituisce i documenti aziendali filtrati in base all'ACL di reparto e ruolo dell'utente."""
    assegnazioni_utente = [a.model_dump() for a in user.tutte_le_assegnazioni()]
    files = []
    for nome in sorted(os.listdir(DOCS_DIR)):
        full = os.path.join(DOCS_DIR, nome)
        if not os.path.isfile(full):
            continue
        ok, _ = utente_puo_leggere_documento(nome, assegnazioni_utente, is_admin=user.is_admin)
        if not ok:
            continue
        acl = ottieni_acl_documento(nome) or {
            "livello_riservatezza": "INTERNO",
            "reparti_autorizzati": ["Tutti"],
            "ruoli_autorizzati": ["admin", "manager", "operatore"],
        }
        stat = os.stat(full)
        files.append({
            "nome": nome,
            "dimensione_kb": round(stat.st_size / 1024, 1),
            "livello_riservatezza": acl["livello_riservatezza"],
            "reparti_autorizzati": acl["reparti_autorizzati"] or ["Tutti"],
        })
    return {"status": "ok", "dati": files}


@router.get("/documenti/{nome_file}/download")
def api_download_documento(
    nome_file: str,
    user: CurrentUser = Depends(get_current_employee),
):
    """Download autenticato con protezione anti-path-traversal e verifica ACL per singolo documento."""
    nome_sicuro = os.path.basename(nome_file)
    target = os.path.abspath(os.path.join(DOCS_DIR, nome_sicuro))
    if os.path.commonpath([os.path.abspath(DOCS_DIR), target]) != os.path.abspath(DOCS_DIR):
        raise HTTPException(status_code=400, detail="Percorso file non valido.")
    if not os.path.isfile(target):
        raise HTTPException(status_code=404, detail="Documento non trovato.")

    assegnazioni_utente = [a.model_dump() for a in user.tutte_le_assegnazioni()]
    ok, motivo = utente_puo_leggere_documento(nome_sicuro, assegnazioni_utente, is_admin=user.is_admin)
    if not ok:
        registra_evento_sicurezza(
            modulo="RAG_ACL",
            livello_rischio="MEDIO",
            azione="DOCUMENT_DOWNLOAD_DENIED",
            dettaglio=motivo,
            utente_o_mittente=user.username,
            contesto=nome_sicuro,
        )
        raise HTTPException(status_code=403, detail=motivo)

    return FileResponse(path=target, filename=nome_sicuro)


@router.post("/documenti/upload")
async def api_upload_documento(
    file: UploadFile = File(...),
    livello_riservatezza: str = Form("INTERNO"),
    reparti_autorizzati: str = Form("Tutti"),
    ruoli_autorizzati: str = Form("admin,manager,operatore"),
    user: CurrentUser = Depends(
        require_department(
            "Assistenza Tecnica",
            "Commerciale",
            "Sicurezza",
            "Segreteria",
            "Amministrazione",
            "Contabilità",
            ruoli_ammessi={"manager"},
        )
    ),
):
    """Solo Manager di reparto e Admin possono caricare nuovi documenti (Magic Bytes + Semantic Firewall + ACL)."""
    nome_sicuro = os.path.basename(file.filename or "").strip()
    if not nome_sicuro:
        raise HTTPException(status_code=400, detail="Nome file non valido.")

    contenuto = await file.read()

    if len(contenuto) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File troppo grande. Limite massimo consentito: {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB.",
        )

    valido, motivo_mb = valida_magic_bytes_upload(contenuto, nome_sicuro)
    if not valido:
        raise HTTPException(status_code=400, detail=motivo_mb)

    testo_estratto = await run_in_threadpool(estrai_testo_da_bytes, contenuto, nome_sicuro)
    if testo_estratto:
        check_sec = await run_in_threadpool(
            analizza_sicurezza_testo,
            testo_estratto,
            f"upload documento '{nome_sicuro}' ({user.username})",
        )
        if not check_sec["sicuro"]:
            raise HTTPException(
                status_code=403,
                detail=f"Upload bloccato dal Semantic Firewall ({check_sec['livello_rischio']}): {check_sec['motivo']}",
            )

    livello_norm = (livello_riservatezza or "INTERNO").strip().upper()
    if livello_norm not in {"PUBBLICO", "INTERNO", "RISERVATO", "CONFIDENZIALE"}:
        livello_norm = "INTERNO"

    reparti_list = [
        r.strip()
        for r in (reparti_autorizzati or "").split(",")
        if r.strip() and r.strip().lower() != "tutti"
    ]
    ruoli_list = [
        r.strip().lower()
        for r in (ruoli_autorizzati or "").split(",")
        if r.strip().lower() in {"admin", "manager", "operatore"}
    ] or ["admin", "manager", "operatore"]

    if livello_norm == "CONFIDENZIALE":
        ruoli_list = [r for r in ruoli_list if r in {"admin", "manager"}] or ["admin", "manager"]

    dest = os.path.join(DOCS_DIR, nome_sicuro)
    with open(dest, "wb") as f:
        f.write(contenuto)

    imposta_acl_documento(
        filename=nome_sicuro,
        reparti_autorizzati=reparti_list,
        ruoli_autorizzati=ruoli_list,
        livello_riservatezza=livello_norm,
        caricato_da=user.username,
    )

    stato_kb = await run_in_threadpool(_sincronizza_indice_kb)
    return {
        "status": "ok",
        "nome": nome_sicuro,
        "filename": nome_sicuro,
        "acl": {
            "livello_riservatezza": livello_norm,
            "reparti_autorizzati": reparti_list or ["Tutti"],
            "ruoli_autorizzati": ruoli_list,
        },
        "messaggio": f"File '{nome_sicuro}' caricato con profilo ACL {livello_norm}. {stato_kb}",
    }


@router.delete("/documenti/{nome_file}")
def api_elimina_documento(
    nome_file: str,
    user: CurrentUser = Depends(require_admin()),
):
    """Eliminazione riservata esclusivamente agli Admin."""
    nome_sicuro = os.path.basename(nome_file)
    target = os.path.join(DOCS_DIR, nome_sicuro)
    if not os.path.isfile(target):
        raise HTTPException(status_code=404, detail="Documento non trovato.")
    os.remove(target)
    _sincronizza_indice_kb()
    return {"status": "ok", "messaggio": f"File '{nome_sicuro}' eliminato."}


def _sincronizza_indice_kb() -> str:
    """Indicizza tutti i file validi in docs/ dentro il motore RBAC-RAG SQLite rispettando le ACL."""
    system_indexer = CurrentUser(
        username="system_kb_indexer",
        ruolo="admin",
        reparto="Direzione",
        jti="system:kb-sync",
    )
    indicizzati = 0

    for nome in sorted(os.listdir(DOCS_DIR)):
        if nome.startswith("."):
            continue
        full = os.path.join(DOCS_DIR, nome)
        if not os.path.isfile(full):
            continue

        with open(full, "rb") as f:
            contenuto = f.read()

        testo = estrai_testo_da_bytes(contenuto, nome)
        if not testo or not testo.strip():
            continue

        acl = ottieni_acl_documento(nome) or {
            "livello_riservatezza": "INTERNO",
            "reparti_autorizzati": [],
            "ruoli_autorizzati": ["admin", "manager", "operatore"],
        }
        try:
            indicizza_documento_rbac(
                nome_file=nome,
                titolo=nome,
                testo=testo,
                user=system_indexer,
                classification=acl["livello_riservatezza"],
                allowed_roles=acl["ruoli_autorizzati"],
                allowed_departments=acl["reparti_autorizzati"] or ["*"],
            )
            indicizzati += 1
        except Exception:
            continue

    return f"Knowledge Base RBAC sincronizzata ({indicizzati} documenti indicizzati)."


@router.post("/documenti/indicizza")
async def api_reindicizza_kb(
    async_mode: bool = Query(False),
    user: CurrentUser = Depends(
        require_department(
            "Assistenza Tecnica",
            "Commerciale",
            "Sicurezza",
            "Segreteria",
            "Amministrazione",
            "Contabilità",
            ruoli_ammessi={"manager"},
        )
    ),
):
    """Forza l'allineamento/indicizzazione della Knowledge Base su tutti i file presenti in docs/."""
    if async_mode:
        job = accoda_job("KB_REINDEX", {"username": user.username}, created_by=user.username)
        return {"status": "queued", "job": job}

    esito = await run_in_threadpool(_sincronizza_indice_kb)
    registra_evento_sicurezza(
        modulo="KB_INDEX",
        livello_rischio="BASSO",
        azione="KB_REINDEXED",
        dettaglio=esito,
        utente_o_mittente=user.username,
        contesto="documenti_panel",
    )
    return {"status": "ok", "messaggio": esito}