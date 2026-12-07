from fastapi import APIRouter, Depends, HTTPException

from src.api.schemas import (
    AggiornaFatturaRequest,
    NuovaFatturaRequest,
    PagamentoRequest,
    SoluzioneRequest,
)
from src.core.auth import CurrentUser
from src.core.capabilities import require_admin, require_department
from src.core.database import aggiorna_soluzione, crea_soluzione, elimina_soluzione
from src.tools.billing_tools import (
    aggiorna_fattura,
    crea_nuova_fattura,
    elimina_fattura,
    gestisci_pagamento,
    ottieni_tutte_le_fatture,
)
from src.workflow.blackboard import registra_flusso_su_blackboard

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Catalogo & Fatturazione"])


# --- SOLUZIONI / CATALOGO ---
@router.post("/soluzioni")
def api_crea_soluzione(
    req: SoluzioneRequest,
    user: CurrentUser = Depends(require_department("Commerciale", ruoli_ammessi={"manager"})),
):
    nuovo_id = crea_soluzione(req.titolo, req.descrizione, req.prezzo, req.icona, req.prompt_precompilato)
    return {"status": "ok", "id": nuovo_id}


@router.put("/soluzioni/{soluzione_id}")
def api_aggiorna_soluzione(
    soluzione_id: int,
    req: SoluzioneRequest,
    user: CurrentUser = Depends(require_department("Commerciale", ruoli_ammessi={"manager"})),
):
    aggiornata = aggiorna_soluzione(
        soluzione_id, req.titolo, req.descrizione, req.prezzo, req.icona, req.prompt_precompilato
    )
    if not aggiornata:
        raise HTTPException(status_code=404, detail="Soluzione non trovata.")
    return {"status": "ok", "messaggio": "Soluzione aggiornata."}


@router.delete("/soluzioni/{soluzione_id}")
def api_elimina_soluzione(
    soluzione_id: int,
    user: CurrentUser = Depends(require_admin()),
):
    eliminata = elimina_soluzione(soluzione_id)
    if not eliminata:
        raise HTTPException(status_code=404, detail="Soluzione non trovata.")
    return {"status": "ok", "messaggio": "Soluzione eliminata."}


# --- FATTURE ---
@router.get("/fatture")
def get_registro_fatture(
    user: CurrentUser = Depends(require_department("Amministrazione", "Contabilità")),
):
    try:
        fatture = ottieni_tutte_le_fatture()
        return {"status": "ok", "dati": fatture}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore SQLite: {str(e)}")


@router.post("/fatture/nuova")
def api_crea_fattura(
    req: NuovaFatturaRequest,
    user: CurrentUser = Depends(require_department("Amministrazione", "Contabilità", ruoli_ammessi={"manager"})),
):
    try:
        numero = crea_nuova_fattura(req.importo)
        return {"status": "ok", "numero_fattura": numero}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/fatture/paga")
def api_paga_fattura(
    req: PagamentoRequest,
    user: CurrentUser = Depends(require_department("Amministrazione", "Contabilità", ruoli_ammessi={"manager"})),
):
    try:
        esito = gestisci_pagamento(req.numero_fattura, req.importo_pagato)
        return {"status": "ok", "messaggio": esito}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/fatture/{numero_fattura:path}")
def api_aggiorna_fattura(
    numero_fattura: str,
    req: AggiornaFatturaRequest,
    user: CurrentUser = Depends(require_department("Amministrazione", "Contabilità", ruoli_ammessi={"manager"})),
):
    try:
        aggiornata = aggiorna_fattura(numero_fattura, req.importo, req.stato)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not aggiornata:
        raise HTTPException(status_code=404, detail=f"Fattura {numero_fattura} non trovata.")
    return {"status": "ok", "messaggio": f"Fattura {numero_fattura} aggiornata."}


@router.delete("/fatture/{numero_fattura:path}")
def api_elimina_fattura(
    numero_fattura: str,
    user: CurrentUser = Depends(require_admin()),
):
    eliminata = elimina_fattura(numero_fattura)
    if not eliminata:
        raise HTTPException(status_code=404, detail=f"Fattura {numero_fattura} non trovata.")
    return {"status": "ok", "messaggio": f"Fattura {numero_fattura} eliminata."}

@router.post("/fatture/nuova")
def api_crea_fattura(
    req: NuovaFatturaRequest,
    user: CurrentUser = Depends(require_department("Amministrazione", "Contabilità", ruoli_ammessi={"manager"})),
):
    try:
        numero = crea_nuova_fattura(req.importo)
        registra_flusso_su_blackboard(
            canale="CONTABILITA",
            richiedente=user.username,
            obiettivo=f"Emissione fattura {numero} (€ {req.importo:.2f})",
            passaggi=[
                {
                    "agente": "AGENTE_CONTABILITA",
                    "obiettivo": f"Creazione fattura {numero}",
                    "esito": f"Emessa fattura {numero} per € {req.importo:.2f}.",
                    "dati": {"numero_fattura": numero, "importo": req.importo},
                }
            ],
        )
        return {"status": "ok", "numero_fattura": numero}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/fatture/paga")
def api_paga_fattura(
    req: PagamentoRequest,
    user: CurrentUser = Depends(require_department("Amministrazione", "Contabilità", ruoli_ammessi={"manager"})),
):
    try:
        esito = gestisci_pagamento(req.numero_fattura, req.importo_pagato)
        registra_flusso_su_blackboard(
            canale="CONTABILITA",
            richiedente=user.username,
            obiettivo=f"Registrazione incasso {req.numero_fattura} (€ {req.importo_pagato:.2f})",
            passaggi=[
                {
                    "agente": "AGENTE_CONTABILITA",
                    "obiettivo": f"Incasso su {req.numero_fattura}",
                    "esito": esito,
                    "dati": {"numero_fattura": req.numero_fattura, "importo_pagato": req.importo_pagato},
                }
            ],
        )
        return {"status": "ok", "messaggio": esito}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))