"""Company documents archive and RBAC Knowledge Base indexing router."""

from __future__ import annotations

import os
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from src.api.deps import DOCS_DIR
from src.core.auth import CurrentUser
from src.core.capabilities import get_current_employee, require_admin, require_any_manager
from src.core.db import registra_evento_sicurezza
from src.core.job_queue import accoda_job, registra_job_handler
from src.core.security import MAX_FILE_SIZE_BYTES
from src.services.documents_service import (
    delete_document,
    list_accessible_documents,
    resolve_document_for_download,
    sync_kb_index,
    validate_and_store_document,
)

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Documents & RBAC Knowledge Base"])


def _job_handler_kb_reindex(payload: dict) -> dict:
    esito = sync_kb_index(docs_dir=DOCS_DIR)
    registra_evento_sicurezza(
        modulo="KB_INDEX",
        livello_rischio="BASSO",
        azione="KB_REINDEXED",
        dettaglio=esito,
        utente_o_mittente=payload.get("username", "sistema"),
        contesto="background_job",
    )
    return {"messaggio": esito}


registra_job_handler("KB_REINDEX", _job_handler_kb_reindex)


@router.get("/documenti")
def api_lista_documenti(user: CurrentUser = Depends(get_current_employee)):
    """Return company documents filtered by the employee's department/role ACL."""
    return {"status": "ok", "dati": list_accessible_documents(user, docs_dir=DOCS_DIR)}


@router.get("/documenti/{nome_file}/download")
def api_download_documento(
    nome_file: str,
    user: CurrentUser = Depends(get_current_employee),
):
    """Authenticated download protected against path traversal/symlinks with per-document ACL."""
    try:
        target, safe_name = resolve_document_for_download(nome_file, user, docs_dir=DOCS_DIR)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(path=target, filename=safe_name)


@router.post("/documenti/upload")
async def api_upload_documento(
    file: UploadFile = File(...),
    livello_riservatezza: str = Form("INTERNO"),
    reparti_autorizzati: str = Form("Tutti"),
    ruoli_autorizzati: str = Form("admin,manager,operatore"),
    user: CurrentUser = Depends(require_any_manager()),
):
    """Allow any department manager or admin to upload documents with Magic Bytes, Firewall, and ACL."""
    nome_sicuro = os.path.basename(file.filename or "").strip()
    if not nome_sicuro:
        raise HTTPException(status_code=400, detail="Nome file non valido.")

    contenuto = await file.read()
    if len(contenuto) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File troppo grande. Limite massimo consentito: {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB.",
        )

    try:
        return await run_in_threadpool(
            validate_and_store_document,
            nome_sicuro,
            contenuto,
            user,
            livello_riservatezza,
            reparti_autorizzati,
            ruoli_autorizzati,
            DOCS_DIR,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/documenti/{nome_file}")
def api_elimina_documento(
    nome_file: str,
    user: CurrentUser = Depends(require_admin()),
):
    """Delete a company document (admin-only) and resynchronize the KB index."""
    try:
        safe_name = delete_document(nome_file, docs_dir=DOCS_DIR)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"status": "ok", "messaggio": f"File '{safe_name}' eliminato."}


@router.post("/documenti/indicizza")
async def api_reindicizza_kb(
    async_mode: bool = Query(False),
    user: CurrentUser = Depends(require_any_manager()),
):
    """Force RBAC Knowledge Base synchronization across all files in docs/."""
    if async_mode:
        job = accoda_job("KB_REINDEX", {"username": user.username}, created_by=user.username)
        return {"status": "queued", "job": job}

    esito = await run_in_threadpool(sync_kb_index, DOCS_DIR)
    registra_evento_sicurezza(
        modulo="KB_INDEX",
        livello_rischio="BASSO",
        azione="KB_REINDEXED",
        dettaglio=esito,
        utente_o_mittente=user.username,
        contesto="documenti_panel",
    )
    return {"status": "ok", "messaggio": esito}
