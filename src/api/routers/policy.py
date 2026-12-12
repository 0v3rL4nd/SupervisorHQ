"""Dynamic Policy Matrix inspection and administration router."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.api.schemas import AggiornaPolicyRuleRequest
from src.core.auth import CurrentUser
from src.core.capabilities import require_admin, require_department
from src.core.config import VALID_ROLES
from src.core.db import registra_evento_sicurezza, salva_policy_rule_db
from src.core.policy_engine import (
    AutonomyLevel,
    reset_policy_matrix_db,
    sincronizza_policy_matrix_db,
)

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Dynamic Policy Matrix"])


@router.get("/policy")
def api_lista_policy_matrix(
    user: CurrentUser = Depends(require_department("Sicurezza")),
):
    """Restituisce la Policy Matrix attiva (accessibile al reparto Sicurezza e agli Admin)."""
    return {"status": "ok", "dati": sincronizza_policy_matrix_db()}


@router.put("/policy/{tool_name}")
def api_aggiorna_policy_rule(
    tool_name: str,
    req: AggiornaPolicyRuleRequest,
    user: CurrentUser = Depends(require_admin()),
):
    """Modifica una regola della Policy Matrix su SQLite (solo Admin) e registra l'evento nel SIEM."""
    ruoli_puliti = sorted({r.strip().lower() for r in req.allowed_roles if r.strip().lower() in VALID_ROLES})
    if not ruoli_puliti:
        raise HTTPException(status_code=400, detail="Seleziona almeno un ruolo valido (admin, manager, operatore).")

    agenti_puliti = sorted({a.strip() for a in req.allowed_agents if a.strip()})
    if not agenti_puliti:
        raise HTTPException(status_code=400, detail="Specifica almeno un agente autorizzato.")

    try:
        autonomy_norm = AutonomyLevel(req.base_autonomy.strip().upper()).value
    except ValueError:
        raise HTTPException(status_code=400, detail="Livello di autonomia non valido.")

    reparti_puliti = None
    if req.allowed_departments is not None:
        lista_rep = sorted({d.strip() for d in req.allowed_departments if d.strip()})
        reparti_puliti = lista_rep if lista_rep else None

    if req.max_auto_amount is not None and req.max_auto_amount < 0:
        raise HTTPException(status_code=400, detail="La soglia importo non può essere negativa.")

    salva_policy_rule_db(
        tool_name=tool_name.strip(),
        allowed_roles=ruoli_puliti,
        allowed_agents=agenti_puliti,
        allowed_departments=reparti_puliti,
        base_autonomy=autonomy_norm,
        max_auto_amount=req.max_auto_amount,
        updated_by=user.username,
    )
    registra_evento_sicurezza(
        modulo="POLICY_MATRIX",
        livello_rischio="ALTO",
        azione="POLICY_UPDATED",
        dettaglio=(
            f"Regola '{tool_name}' aggiornata: ruoli={ruoli_puliti}, reparti={reparti_puliti or 'TUTTI'}, "
            f"autonomia={autonomy_norm}, soglia={req.max_auto_amount}"
        ),
        utente_o_mittente=user.username,
        contesto="policy_editor",
    )
    return {"status": "ok", "dati": sincronizza_policy_matrix_db()}


@router.post("/policy/reset")
def api_reset_policy_matrix(user: CurrentUser = Depends(require_admin())):
    """Ripristina l'intera Policy Matrix ai valori di fabbrica (solo Admin)."""
    dati = reset_policy_matrix_db(username=user.username)
    registra_evento_sicurezza(
        modulo="POLICY_MATRIX",
        livello_rischio="ALTO",
        azione="POLICY_RESET",
        dettaglio="Policy Matrix ripristinata ai valori di default.",
        utente_o_mittente=user.username,
        contesto="policy_editor",
    )
    return {"status": "ok", "dati": dati}
