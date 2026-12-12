"""Customer CRM registry, profile context, and history import router."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from src.api.schemas import AggiornaCrmRequest
from src.core.auth import CurrentUser
from src.core.capabilities import get_current_employee
from src.core.db import lista_clienti_crm, ottieni_contesto_crm_cliente
from src.services.crm_service import import_crm_from_history, save_crm_profile

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Customer CRM"])


@router.get("/crm/clienti")
def api_lista_crm_clienti(
    limite: int = Query(100, ge=1, le=200),
    user: CurrentUser = Depends(get_current_employee),
):
    """Return the unified CRM customer directory with ticket and invoice counts."""
    return {"status": "ok", "dati": lista_clienti_crm(limite=limite)}


@router.post("/crm/clienti")
def api_salva_cliente_crm(
    req: AggiornaCrmRequest,
    user: CurrentUser = Depends(get_current_employee),
):
    """Create or update a CRM customer profile with Semantic Firewall validation."""
    try:
        email = save_crm_profile(
            email_cliente=req.email_cliente,
            ragione_sociale=req.ragione_sociale,
            tier_cliente=req.tier_cliente,
            nota_aggiuntiva=req.nota_aggiuntiva,
            username=user.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "ok", "messaggio": f"Scheda CRM aggiornata per {email}."}


@router.get("/crm/clienti/{email_cliente}")
def api_dettaglio_cliente_crm(
    email_cliente: str,
    user: CurrentUser = Depends(get_current_employee),
):
    """Return CRM profile, historical notes, recent tickets, and invoices for a customer."""
    return {"status": "ok", "dati": ottieni_contesto_crm_cliente(email_cliente)}


@router.post("/crm/importa-da-storico")
def api_importa_crm_da_storico(user: CurrentUser = Depends(get_current_employee)):
    """Import distinct customer emails from existing support tickets and invoices into CRM."""
    importati = import_crm_from_history()
    return {"status": "ok", "importati": importati, "messaggio": f"Importati {importati} nuovi profili CRM."}
