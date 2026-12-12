"""Employee user management and multi-role RBAC assignment router (Admin only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.api.schemas import AggiornaAssegnazioniRequest, CreaDipendenteRequest
from src.core.auth import CurrentUser
from src.core.capabilities import require_admin
from src.core.db import (
    crea_dipendente,
    elimina_dipendente,
    imposta_assegnazioni_dipendente,
    lista_dipendenti,
    ottieni_assegnazioni_dipendente,
    registra_evento_sicurezza,
)

router = APIRouter(prefix="/api/v1/amministrazione", tags=["Users & Multi-Role RBAC"])


@router.get("/utenti")
def api_lista_utenti_admin(user: CurrentUser = Depends(require_admin())):
    """Restituisce tutti i dipendenti con le relative assegnazioni (ruolo, reparto). Solo Admin."""
    utenti = lista_dipendenti()
    for u in utenti:
        u["assegnazioni"] = ottieni_assegnazioni_dipendente(u["username"])
    return {"status": "ok", "dati": utenti}


@router.post("/utenti")
def api_crea_utente_admin(
    req: CreaDipendenteRequest,
    user: CurrentUser = Depends(require_admin()),
):
    """Crea un nuovo account dipendente da GUI Admin e registra l'evento nel Mini-SIEM."""
    try:
        creato = crea_dipendente(
            username=req.username,
            password=req.password,
            nome_completo=req.nome_completo,
            ruolo=req.ruolo,
            reparto=req.reparto,
        )
        registra_evento_sicurezza(
            modulo="RBAC_ADMIN",
            livello_rischio="ALTO",
            azione="USER_CREATED",
            dettaglio=(
                f"Nuovo utente '{creato['username']}' creato "
                f"(ruolo={creato['ruolo']}, reparto={creato['reparto']})."
            ),
            utente_o_mittente=user.username,
            contesto="admin_panel",
        )
        return {"status": "ok", "dati": creato}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/utenti/{target_username}/assegnazioni")
def api_aggiorna_assegnazioni_utente(
    target_username: str,
    req: AggiornaAssegnazioniRequest,
    user: CurrentUser = Depends(require_admin()),
):
    """Aggiorna le coppie (ruolo, reparto) di un dipendente e registra l'evento in audit log."""
    try:
        nuove = imposta_assegnazioni_dipendente(target_username, req.assegnazioni)
        registra_evento_sicurezza(
            modulo="RBAC_ADMIN",
            livello_rischio="MEDIO",
            azione="RUOLI_AGGIORNATI",
            dettaglio=f"Assegnazioni aggiornate per '{target_username}': {nuove}",
            utente_o_mittente=user.username,
            contesto="admin_panel",
        )
        return {"status": "ok", "dati": nuove}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/utenti/{target_username}")
def api_elimina_utente_admin(
    target_username: str,
    user: CurrentUser = Depends(require_admin()),
):
    """Elimina un dipendente dal sistema e invalida i suoi token JWT (solo Admin)."""
    target = target_username.strip()
    if target.lower() == user.username.lower():
        raise HTTPException(
            status_code=400,
            detail="Non puoi eliminare il tuo stesso account amministratore mentre sei connesso.",
        )

    eliminato = elimina_dipendente(target)
    if not eliminato:
        raise HTTPException(status_code=404, detail=f"Utente '{target}' non trovato.")

    registra_evento_sicurezza(
        modulo="RBAC_ADMIN",
        livello_rischio="ALTO",
        azione="USER_DELETED",
        dettaglio=f"Account dipendente '{target}' eliminato e sessioni revocate.",
        utente_o_mittente=user.username,
        contesto="admin_panel",
    )
    return {"status": "ok", "messaggio": f"Utente '{target}' eliminato con successo."}
