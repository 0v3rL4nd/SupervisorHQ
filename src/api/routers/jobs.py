"""Background async job status inspection router."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.core.job_queue import lista_jobs, ottieni_job
from src.core.auth import CurrentUser
from src.core.capabilities import get_current_employee

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Background Jobs"])


@router.get("/jobs")
def api_lista_background_jobs(
    limite: int = 30,
    user: CurrentUser = Depends(get_current_employee),
):
    """Restituisce lo stato dei job asincroni in coda o completati."""
    return {"status": "ok", "dati": lista_jobs(limite=min(limite, 100))}


@router.get("/jobs/{job_id}")
def api_dettaglio_background_job(
    job_id: str,
    user: CurrentUser = Depends(get_current_employee),
):
    """Restituisce stato e risultato di uno specifico job asincrono."""
    job = ottieni_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' non trovato.")
    return {"status": "ok", "dati": job}
